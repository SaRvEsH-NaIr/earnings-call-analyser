"""Unit tests for Qdrant indexing helpers and hybrid search."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from qdrant_client import models

from ingest.chunker import TranscriptChunk
from retrieval.index import (
    DENSE_DIM,
    DENSE_VECTOR_NAME,
    SPARSE_VECTOR_NAME,
    embed_documents_gemini,
    ensure_collection,
    make_point_id,
)
from retrieval.search import search


def test_make_point_id_is_deterministic_and_unique():
    id_a1 = make_point_id("infosys", "FY26_Q1", 0)
    id_a2 = make_point_id("infosys", "FY26_Q1", 0)
    id_b = make_point_id("infosys", "FY26_Q1", 1)
    id_c = make_point_id("asian_paints", "FY26_Q1", 0)

    assert id_a1 == id_a2
    assert id_a1 != id_b
    assert id_a1 != id_c


def test_ensure_collection_creates_dense_sparse_and_indexes():
    qdrant = MagicMock()
    qdrant.collection_exists.return_value = False

    name = ensure_collection(qdrant, collection_name="test_collection")

    assert name == "test_collection"
    qdrant.create_collection.assert_called_once()
    kwargs = qdrant.create_collection.call_args.kwargs
    assert kwargs["vectors_config"][DENSE_VECTOR_NAME].size == DENSE_DIM
    assert kwargs["vectors_config"][DENSE_VECTOR_NAME].distance == models.Distance.COSINE
    assert kwargs["sparse_vectors_config"][SPARSE_VECTOR_NAME].modifier == models.Modifier.IDF

    indexed_fields = [c.kwargs["field_name"] for c in qdrant.create_payload_index.call_args_list]
    assert indexed_fields == ["company", "quarter", "speaker_role"]


def test_embed_documents_gemini_uses_wrapped_contents_and_counts_requests():
    mock_gemini = MagicMock()
    mock_gemini.models.embed_content.return_value = SimpleNamespace(
        embeddings=[SimpleNamespace(values=[0.1] * 4), SimpleNamespace(values=[0.2] * 4)]
    )

    vectors, reqs = embed_documents_gemini(
        ["chunk one", "chunk two"],
        client=mock_gemini,
        batch_size=10,
        pause_seconds=0.0,
    )

    assert reqs == 1
    assert len(vectors) == 2


def test_search_builds_hybrid_rrf_query_with_filters():
    mock_qdrant = MagicMock()
    chunk = TranscriptChunk(
        company="infosys",
        quarter="FY26_Q1",
        speaker="Jayesh Sanghrajka",
        speaker_role="management",
        section="remarks",
        page_start=5,
        page_end=6,
        text="Our operating margin guidance for the year is 20% to 22%.",
    )
    mock_qdrant.query_points.return_value = SimpleNamespace(
        points=[SimpleNamespace(id="abc-123", score=0.85, payload=chunk.model_dump())]
    )

    mock_gemini = MagicMock()
    mock_gemini.models.embed_content.return_value = SimpleNamespace(
        embeddings=[SimpleNamespace(values=[0.5] * 4)]
    )

    mock_bm25 = MagicMock()
    mock_bm25.query_embed.return_value = iter(
        [
            SimpleNamespace(
                indices=SimpleNamespace(tolist=lambda: [1, 2]),
                values=SimpleNamespace(tolist=lambda: [0.4, 0.6]),
            )
        ]
    )

    results = search(
        "What is the operating margin guidance?",
        company="infosys",
        quarter="FY26_Q1",
        speaker_role="management",
        limit=5,
        qdrant_client=mock_qdrant,
        gemini_client=mock_gemini,
        sparse_model=mock_bm25,
        collection_name="test_collection",
    )

    assert len(results) == 1
    assert results[0].id == "abc-123"
    assert results[0].speaker == "Jayesh Sanghrajka"
    assert results[0].speaker_role == "management"
    assert results[0].page_start == 5
    assert results[0].page_end == 6

    query_kwargs = mock_qdrant.query_points.call_args.kwargs
    assert len(query_kwargs["prefetch"]) == 2
    assert query_kwargs["query"].fusion == models.Fusion.RRF
    filter_keys = [c.key for c in query_kwargs["query_filter"].must]
    assert filter_keys == ["company", "quarter", "speaker_role"]
