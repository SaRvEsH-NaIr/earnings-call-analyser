"""Index processed transcript JSONL chunks into Qdrant (dense Gemini + sparse BM25)."""

from __future__ import annotations

import argparse
import os
import time
import uuid
from collections.abc import Iterable
from pathlib import Path

from dotenv import load_dotenv
from fastembed import SparseTextEmbedding
from google import genai
from google.genai import types
from qdrant_client import QdrantClient, models

from ingest.chunker import TranscriptChunk

COLLECTION_NAME = os.environ.get("QDRANT_COLLECTION", "earnings_transcripts")
EMBEDDING_MODEL = "gemini-embedding-2"
DENSE_VECTOR_NAME = "dense"
SPARSE_VECTOR_NAME = "bm25"
DENSE_DIM = 3072
BM25_MODEL = "Qdrant/bm25"

_POINT_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def get_qdrant_client() -> QdrantClient:
    """Create a QdrantClient from environment variables."""
    load_dotenv()
    return QdrantClient(
        url=os.environ["QDRANT_URL"],
        api_key=os.environ["QDRANT_API_KEY"],
        timeout=60,
    )


def get_collection_name() -> str:
    """Return configured Qdrant collection name."""
    load_dotenv()
    return os.environ.get("QDRANT_COLLECTION", COLLECTION_NAME)


def make_point_id(company: str, quarter: str, chunk_index: int) -> str:
    """Build a deterministic UUIDv5 point ID from company, quarter, and chunk number."""
    return str(uuid.uuid5(_POINT_NAMESPACE, f"{company}:{quarter}:{chunk_index}"))


def ensure_collection(client: QdrantClient, collection_name: str | None = None) -> str:
    """Create the Qdrant collection and payload indexes if they do not exist."""
    name = collection_name or get_collection_name()
    if not client.collection_exists(name):
        client.create_collection(
            collection_name=name,
            vectors_config={
                DENSE_VECTOR_NAME: models.VectorParams(
                    size=DENSE_DIM,
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                SPARSE_VECTOR_NAME: models.SparseVectorParams(
                    modifier=models.Modifier.IDF,
                )
            },
        )

    for field_name in ("company", "quarter", "speaker_role"):
        client.create_payload_index(
            collection_name=name,
            field_name=field_name,
            field_schema=models.PayloadSchemaType.KEYWORD,
        )
    return name


def load_chunks(jsonl_path: str | Path) -> list[TranscriptChunk]:
    """Load TranscriptChunk records from a JSONL file."""
    path = Path(jsonl_path)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [TranscriptChunk.model_validate_json(line) for line in lines]


def _batched(items: list[str], size: int) -> Iterable[list[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _embed_with_retry(
    gemini_client: genai.Client,
    model: str,
    contents: object,
    max_retries: int = 4,
) -> types.EmbedContentResponse:
    """Call Gemini embed_content with exponential backoff on rate-limit errors."""
    delay = 2.0
    for attempt in range(max_retries):
        try:
            return gemini_client.models.embed_content(
                model=model,
                contents=contents,
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_DOCUMENT",
                    output_dimensionality=DENSE_DIM,
                ),
            )
        except Exception as exc:
            is_rate_limit = "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc)
            if not is_rate_limit or attempt == max_retries - 1:
                raise
            time.sleep(delay)
            delay *= 2
    raise RuntimeError("Unreachable retry exit")


def embed_documents_gemini(
    texts: list[str],
    client: genai.Client | None = None,
    model: str | None = None,
    batch_size: int = 10,
    pause_seconds: float = 1.0,
) -> tuple[list[list[float]], int]:
    """Embed document chunks with gemini-embedding-2, returning (vectors, api_request_count)."""
    load_dotenv()
    gemini_client = client or genai.Client()
    embed_model = model or os.environ.get("GEMINI_EMBEDDING_MODEL", EMBEDDING_MODEL)

    vectors: list[list[float]] = []
    request_count = 0

    batches = list(_batched(texts, batch_size))
    for batch_idx, batch in enumerate(batches):
        # Wrap each text as Content so gemini-embedding-2 emits one vector per chunk.
        contents = [types.Content(parts=[types.Part(text=t)]) for t in batch]
        response = _embed_with_retry(gemini_client, embed_model, contents)
        request_count += 1
        batch_embeddings = [item.values or [] for item in (response.embeddings or [])]

        if len(batch_embeddings) != len(batch):
            # Fallback to single-chunk calls if a provider returns an aggregated embedding.
            batch_embeddings = []
            for single_text in batch:
                if pause_seconds > 0:
                    time.sleep(pause_seconds)
                single_resp = _embed_with_retry(gemini_client, embed_model, single_text)
                request_count += 1
                batch_embeddings.append((single_resp.embeddings or [])[0].values or [])

        vectors.extend(batch_embeddings)
        if pause_seconds > 0 and batch_idx < len(batches) - 1:
            time.sleep(pause_seconds)

    return vectors, request_count


def embed_documents_bm25(
    texts: list[str],
    sparse_model: SparseTextEmbedding | None = None,
) -> list[models.SparseVector]:
    """Generate FastEmbed BM25 sparse vectors for document chunks."""
    bm25 = sparse_model or SparseTextEmbedding(model_name=BM25_MODEL)
    return [
        models.SparseVector(
            indices=vec.indices.tolist(),
            values=vec.values.tolist(),
        )
        for vec in bm25.embed(texts)
    ]


def index_jsonl(
    jsonl_paths: list[Path],
    batch_size: int = 10,
    pause_seconds: float = 1.0,
    upsert_batch_size: int = 16,
) -> dict[str, int | float]:
    """Embed chunks from JSONL files and upsert into Qdrant with deterministic IDs."""
    t0 = time.perf_counter()
    qdrant = get_qdrant_client()
    collection_name = ensure_collection(qdrant)
    sparse_model = SparseTextEmbedding(model_name=BM25_MODEL)
    gemini = genai.Client()

    total_chunks = 0
    total_requests = 0

    for path in jsonl_paths:
        chunks = load_chunks(path)
        if not chunks:
            continue

        texts = [c.text for c in chunks]
        dense_vectors, reqs = embed_documents_gemini(
            texts,
            client=gemini,
            batch_size=batch_size,
            pause_seconds=pause_seconds,
        )
        sparse_vectors = embed_documents_bm25(texts, sparse_model=sparse_model)
        total_requests += reqs

        points: list[models.PointStruct] = []
        for idx, (chunk, dense_vec, sparse_vec) in enumerate(
            zip(chunks, dense_vectors, sparse_vectors, strict=True)
        ):
            payload = chunk.model_dump()
            payload["chunk_index"] = idx
            points.append(
                models.PointStruct(
                    id=make_point_id(chunk.company, chunk.quarter, idx),
                    vector={
                        DENSE_VECTOR_NAME: dense_vec,
                        SPARSE_VECTOR_NAME: sparse_vec,
                    },
                    payload=payload,
                )
            )

        for start in range(0, len(points), upsert_batch_size):
            qdrant.upsert(
                collection_name=collection_name,
                points=points[start : start + upsert_batch_size],
            )
        total_chunks += len(points)
        print(
            f"Indexed {path.name}: {len(points)} chunks ({reqs} Gemini requests)",
            flush=True,
        )

    elapsed = time.perf_counter() - t0
    count_resp = qdrant.count(collection_name=collection_name, exact=True)
    return {
        "chunks_indexed": total_chunks,
        "gemini_requests": total_requests,
        "collection_points": count_resp.count,
        "elapsed_seconds": round(elapsed, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Index transcript JSONL chunks into Qdrant.")
    parser.add_argument("jsonl_paths", nargs="+", type=Path, help="Processed JSONL files.")
    parser.add_argument("--batch-size", type=int, default=10, help="Gemini embed batch size.")
    parser.add_argument(
        "--pause",
        type=float,
        default=1.0,
        help="Seconds to pause between Gemini API calls.",
    )
    args = parser.parse_args()

    stats = index_jsonl(
        args.jsonl_paths,
        batch_size=args.batch_size,
        pause_seconds=args.pause,
    )
    print(stats)


if __name__ == "__main__":
    main()
