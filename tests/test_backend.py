import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from retrieval import answer as qa


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CALLSCOPE_LOCAL", "1")
    monkeypatch.setenv("CALLSCOPE_EXTRACTIVE", "1")
    clear_cache = qa.load_call.cache_clear
    clear_cache()
    main.requests.clear()
    with TestClient(main.app) as c:
        yield c
    clear_cache()
    main.requests.clear()


def test_public_snapshot(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}
    calls = client.get("/api/companies").json()
    assert {x["company"] for x in calls} == {"asian_paints", "infosys"}
    for company in calls:
        assert len(company["quarters"]) >= 6
        for quarter in company["quarters"]:
            params = {"company": company["company"], "quarter": quarter}
            cards = client.get("/api/claims", params=params).json()
            summary = client.get("/api/summary", params=params).json()
            assert len(cards) == summary.pop("total") == sum(summary.values()) > 0
            assert all(isinstance(c["reviewed"], bool) and c["page"] > 0 for c in cards)


def test_citations_and_limit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = qa.Source(
        company="infosys",
        quarter="FY26_Q1",
        speaker="CFO",
        page_start=3,
        page_end=4,
        text="Operating margin guidance is 20 to 22 percent.",
    )
    monkeypatch.setattr(qa, "load_call", lambda *_: (source,))
    monkeypatch.setenv("CALLSCOPE_EXTRACTIVE", "0")
    monkeypatch.setattr(
        qa, "generate", lambda *_: {"answer": "20 to 22 percent", "ids": [0]}
    )
    body = {
        "company": "infosys",
        "quarter": "FY26_Q1",
        "question": "What is operating margin guidance?",
    }
    r = client.post("/api/chat", json=body)
    assert (
        r.json()["sources"] == [source.model_dump()] and "p.3-4" in r.json()["answer"]
    )
    monkeypatch.setattr(
        qa, "generate", lambda *_: {"answer": "Unsupported", "ids": [6]}
    )
    assert client.post("/api/chat", json=body).json() == {
        "answer": qa.EMPTY,
        "sources": [],
    }
    for _ in range(8):
        assert client.post("/api/chat", json=body).status_code == 200
    limited = client.post("/api/chat", json=body)
    assert limited.status_code == 429 and "Retry-After" in limited.headers


def test_ten_reference_questions(client: TestClient) -> None:
    if not Path("data/processed").exists():
        pytest.skip("Local transcript files required")
    data = json.loads(Path("eval/results/baseline.json").read_text(encoding="utf8"))
    assert len(data["questions"]) == 10
    for q in data["questions"]:
        payload = {k: q[k] for k in ("company", "quarter", "question")}
        result = client.post("/api/chat", json=payload).json()
        assert any(
            s["speaker"] in q["expected_speakers"]
            and s["page_start"] <= p <= s["page_end"]
            and qa.cite(qa.Source.model_validate(s)) in result["answer"]
            for p in q["expected_pages"]
            for s in result["sources"]
        ), q["question"]
