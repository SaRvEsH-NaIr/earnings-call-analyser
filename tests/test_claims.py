from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest
from google.genai.errors import APIError
from pydantic import ValidationError

from claims.compare import compare
from claims.extract import Extraction, extract, resolve_period
from claims.models import GOLD, NO_CLAIMS, RAW, Claim, append, rows
from claims.review import review

ROW = {
    "chunk_id": "infosys_FY26_Q1_1",
    "company": "infosys",
    "call_quarter": "FY26_Q1",
    "metric": "operating_margin",
    "comparison": "range",
    "low": 20,
    "high": 22,
    "period": "FY26",
    "period_type": "full_year",
    "basis": "unspecified",
    "speaker": "CFO",
    "page": 2,
    "quote": "We expect operating margin of 20-22% this year.",
}


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"metric": "none", "comparison": "none", "low": None, "high": None},
        {"comparison": "approx", "high": 20},
        {"comparison": "at_most", "low": None},
        {"comparison": "at_least", "high": None},
    ],
)
def test_valid(changes: dict) -> None:
    Claim.model_validate(ROW | changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"metric": "none"},
        {"high": None},
        {"low": None},
        {"comparison": "at_least", "low": None},
        {"comparison": "at_most", "high": None},
        {"comparison": "approx"},
        {"comparison": "approx", "low": None, "high": None},
        {"metric": "unknown"},
    ],
)
def test_invalid(changes: dict) -> None:
    with pytest.raises(ValidationError):
        Claim.model_validate(ROW | changes)


@pytest.mark.parametrize(
    "ref,explicit,quarter,expected",
    [
        ("current_fy", None, "FY26_Q1", ("FY26", "full_year")),
        ("next_fy", None, "FY26_Q4", ("FY27", "full_year")),
        ("current_quarter", None, "FY26_Q2", ("FY26_Q2", "quarter")),
        ("next_quarter", None, "FY26_Q2", ("FY26_Q3", "quarter")),
        ("next_quarter", None, "FY26_Q4", ("FY27_Q1", "quarter")),
        ("unclear", None, "FY26_Q1", (None, None)),
        ("current_fy", "FY28_Q2", "FY26_Q1", ("FY28_Q2", "quarter")),
        ("unclear", "FY28", "FY26_Q1", ("FY28", "full_year")),
    ],
)
def test_period(ref: str, explicit: str | None, quarter: str, expected: tuple) -> None:
    assert resolve_period(ref, explicit, quarter) == expected


def test_compare() -> None:
    gold = [dict(ROW, source="blind"), dict(ROW, chunk_id="other")]
    predictions = [dict(ROW, low=19), dict(ROW, quote="extra")]
    result = compare(gold, predictions)
    assert result["matched"] == result["missed"] == result["extra"] == 1
    assert result["accuracy"]["low"] == 0
    assert result["accuracy"]["high"] == 1
    assert compare(gold, predictions + [gold[1]], blind=True)["extra"] == 1
    assert compare(gold, [], blind=True)["missed"] == 1


def test_relaxed_matching() -> None:
    short = dict(ROW, quote=ROW["quote"].rstrip("."), low=19)
    assert compare([ROW], [short])["matched"] == 0
    result = compare([ROW], [short], relaxed=True)
    assert result["matched"] == 1 and result["complete"] == 0
    assert result["f1"] == 1 and result["accuracy"]["low"] == 0
    assert compare([ROW], [dict(short, chunk_id="other")], relaxed=True)["matched"] == 0
    assert compare([ROW], [dict(short, quote="margin")], relaxed=True)["matched"] == 0
    second = dict(ROW, quote=ROW["quote"] + " Thank you.")
    assert compare([second, ROW], [short], relaxed=True)["matched"] == 0
    exact = compare([second, ROW], [ROW], relaxed=True)
    assert exact["exact"] == exact["matched"] == 1
    assert exact["missed"] == 1


def test_question_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    path = Path("qa.jsonl")
    base = {
        "company": "infosys",
        "quarter": "FY26_Q1",
        "section": "qna",
        "page_start": 1,
        "page_end": 1,
    }
    append(
        path, dict(base, speaker="Analyst", speaker_role="analyst", text=ROW["quote"])
    )
    answer = dict(
        base,
        speaker="CFO",
        speaker_role="management",
        analyst="Analyst",
        text="We maintain our guidance.",
    )
    append(path, answer)
    append(path, answer)
    client = MagicMock()
    generate = client.models.generate_content
    generate.return_value.parsed = Extraction.model_validate(
        {"claims": [dict(ROW, period_ref="current_fy", explicit_period=None)]}
    )
    with patch("claims.extract.time.sleep"):
        extract(path, 2, client, "mock")
    assert ROW["quote"] in generate.call_args_list[0].kwargs["contents"]
    assert ROW["quote"] not in generate.call_args_list[1].kwargs["contents"]
    assert not list(rows(RAW))


def test_extract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    path = Path("chunks.jsonl")
    chunk = {
        "company": "infosys",
        "quarter": "FY26_Q1",
        "speaker": "CFO",
        "speaker_role": "management",
        "section": "remarks",
        "page_start": 2,
        "page_end": 3,
        "text": ROW["quote"],
    }
    for item in [
        dict(chunk, speaker_role="analyst"),
        chunk,
        dict(chunk, text="Hello"),
        dict(chunk, text="Outlook " * 100),
        chunk,
    ]:
        append(path, item)
    client = MagicMock()
    generate = client.models.generate_content
    draft = Extraction.model_validate(
        {
            "claims": [
                dict(
                    ROW,
                    period_ref="current_fy",
                    explicit_period=None,
                    speaker="wrong",
                    page=9,
                )
            ]
        }
    )
    generate.side_effect = [
        APIError(429, {}),
        SimpleNamespace(parsed=draft),
        SimpleNamespace(parsed=Extraction(claims=[])),
    ]
    with patch("claims.extract.time.sleep") as sleep:
        extract(path, 2, client, "mock")
    assert generate.call_count == 3
    assert generate.call_args.kwargs["config"].response_schema is Extraction
    assert sleep.call_args_list == [call(5), call(4)]
    assert list(rows(RAW)) == [ROW]
    assert list(rows(NO_CLAIMS)) == [
        {"chunk_id": "infosys_FY26_Q1_3", "text": "Outlook " * 75}
    ]
    extract(path, 2, client, "mock")
    assert generate.call_count == 3


def test_timeout_and_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    path = Path("chunks.jsonl")
    for _ in range(2):
        append(
            path,
            {
                "company": "infosys",
                "quarter": "FY26_Q1",
                "speaker": "CFO",
                "speaker_role": "management",
                "section": "remarks",
                "page_start": 2,
                "page_end": 2,
                "text": ROW["quote"],
            },
        )
    client = MagicMock()
    generate = client.models.generate_content
    empty = SimpleNamespace(parsed=Extraction(claims=[]))
    generate.side_effect = [TimeoutError] * 4 + [empty, APIError(503, {}), empty]
    with patch("claims.extract.time.sleep") as sleep:
        extract(path, 2, client, "mock")
        assert [r["chunk_id"] for r in rows(NO_CLAIMS)] == ["infosys_FY26_Q1_1"]
        extract(path, 2, client, "mock")
    assert sleep.call_args_list == [call(n) for n in (5, 15, 30, 4, 5)]
    (failure,) = rows(Path("eval/failed_chunks.jsonl"))
    assert failure["chunk_id"] == "infosys_FY26_Q1_0"
    assert failure["attempts"] == 4
    assert failure["error"] == "TimeoutError"
    assert [r["chunk_id"] for r in rows(NO_CLAIMS)] == [
        "infosys_FY26_Q1_1",
        "infosys_FY26_Q1_0",
    ]


def test_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    append(RAW, ROW)
    append(RAW, dict(ROW, quote="discard"))
    edits = ["null" if f == "low" else "" for f in Claim.model_fields]
    fixes = [{"low": "19", "quote": "corrected"}.get(f, "") for f in Claim.model_fields]
    with patch("builtins.input", side_effect=["e", *edits, "e", *fixes, "d"]):
        review()
    with patch("builtins.input", side_effect=AssertionError):
        review()
    assert list(rows(GOLD)) == [
        dict(
            ROW,
            low=19,
            quote="corrected",
            edited=True,
            edited_fields=["low", "quote"],
            original_quote=ROW["quote"],
        )
    ]
