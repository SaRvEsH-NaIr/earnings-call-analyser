"""Hybrid search (Gemini dense + FastEmbed BM25) over Qdrant transcript chunks."""

from __future__ import annotations

import argparse
import os
from functools import lru_cache

from dotenv import load_dotenv
from fastembed import SparseTextEmbedding
from google import genai
from google.genai import types
from pydantic import BaseModel
from qdrant_client import QdrantClient, models

from retrieval.index import (
    BM25_MODEL,
    DENSE_DIM,
    DENSE_VECTOR_NAME,
    EMBEDDING_MODEL,
    SPARSE_VECTOR_NAME,
    get_collection_name,
    get_qdrant_client,
)


class SearchResult(BaseModel):
    """Single hybrid-search match with citation metadata."""

    id: str
    score: float
    company: str
    quarter: str
    speaker: str
    speaker_role: str = ""
    section: str
    page_start: int
    page_end: int
    analyst: str | None = None
    text: str


@lru_cache(maxsize=1)
def _get_bm25_model() -> SparseTextEmbedding:
    return SparseTextEmbedding(model_name=BM25_MODEL)


@lru_cache(maxsize=1)
def _get_gemini_client() -> genai.Client:
    load_dotenv()
    return genai.Client()


def _build_filter(
    company: str | None,
    quarter: str | None,
    speaker_role: str | None = None,
) -> models.Filter | None:
    conditions: list[models.FieldCondition] = []
    if company:
        conditions.append(
            models.FieldCondition(
                key="company",
                match=models.MatchValue(value=company),
            )
        )
    if quarter:
        conditions.append(
            models.FieldCondition(
                key="quarter",
                match=models.MatchValue(value=quarter),
            )
        )
    if speaker_role:
        conditions.append(
            models.FieldCondition(
                key="speaker_role",
                match=models.MatchValue(value=speaker_role),
            )
        )
    return models.Filter(must=conditions) if conditions else None


def embed_query_gemini(question: str, client: genai.Client | None = None) -> list[float]:
    """Embed a search query using gemini-embedding-2."""
    load_dotenv()
    gemini = client or _get_gemini_client()
    model = os.environ.get("GEMINI_EMBEDDING_MODEL", EMBEDDING_MODEL)
    response = gemini.models.embed_content(
        model=model,
        contents=question,
        config=types.EmbedContentConfig(
            task_type="RETRIEVAL_QUERY",
            output_dimensionality=DENSE_DIM,
        ),
    )
    return (response.embeddings or [])[0].values or []


def embed_query_bm25(
    question: str,
    sparse_model: SparseTextEmbedding | None = None,
) -> models.SparseVector:
    """Embed a search query with FastEmbed BM25."""
    bm25 = sparse_model or _get_bm25_model()
    vec = next(bm25.query_embed(question))
    return models.SparseVector(
        indices=vec.indices.tolist(),
        values=vec.values.tolist(),
    )


def search(
    question: str,
    company: str | None = None,
    quarter: str | None = None,
    speaker_role: str | None = None,
    limit: int = 5,
    prefetch_limit: int = 20,
    qdrant_client: QdrantClient | None = None,
    gemini_client: genai.Client | None = None,
    sparse_model: SparseTextEmbedding | None = None,
    collection_name: str | None = None,
) -> list[SearchResult]:
    """Run hybrid dense + BM25 search with RRF fusion and metadata filters."""
    qdrant = qdrant_client or get_qdrant_client()
    collection = collection_name or get_collection_name()
    query_filter = _build_filter(company=company, quarter=quarter, speaker_role=speaker_role)

    dense_query = embed_query_gemini(question, client=gemini_client)
    sparse_query = embed_query_bm25(question, sparse_model=sparse_model)

    response = qdrant.query_points(
        collection_name=collection,
        prefetch=[
            models.Prefetch(
                query=dense_query,
                using=DENSE_VECTOR_NAME,
                filter=query_filter,
                limit=prefetch_limit,
            ),
            models.Prefetch(
                query=sparse_query,
                using=SPARSE_VECTOR_NAME,
                filter=query_filter,
                limit=prefetch_limit,
            ),
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        query_filter=query_filter,
        limit=limit,
        with_payload=True,
    )

    results: list[SearchResult] = []
    for point in response.points:
        payload = point.payload or {}
        results.append(
            SearchResult(
                id=str(point.id),
                score=float(point.score),
                company=str(payload.get("company", "")),
                quarter=str(payload.get("quarter", "")),
                speaker=str(payload.get("speaker", "")),
                speaker_role=str(payload.get("speaker_role", "")),
                section=str(payload.get("section", "")),
                page_start=int(payload.get("page_start", 1)),
                page_end=int(payload.get("page_end", 1)),
                analyst=payload.get("analyst"),
                text=str(payload.get("text", "")),
            )
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Hybrid search over indexed earnings transcripts.")
    parser.add_argument("question", help="Search query.")
    parser.add_argument("--company", default=None, help="Company filter (e.g. infosys).")
    parser.add_argument("--quarter", default=None, help="Quarter filter (e.g. FY26_Q1).")
    parser.add_argument("--role", default=None, help="Speaker role filter (management/analyst).")
    parser.add_argument("--limit", type=int, default=5, help="Number of results to return.")
    args = parser.parse_args()

    hits = search(
        args.question,
        company=args.company,
        quarter=args.quarter,
        speaker_role=args.role,
        limit=args.limit,
    )
    for rank, hit in enumerate(hits, start=1):
        pages = f"p.{hit.page_start}" if hit.page_start == hit.page_end else f"p.{hit.page_start}-{hit.page_end}"
        print(
            f"[{rank}] score={hit.score:.4f} | {hit.company} {hit.quarter} | "
            f"{hit.section} | {hit.speaker} | {pages}"
        )
        print(f"    {hit.text[:220]}...\n")


if __name__ == "__main__":
    main()
