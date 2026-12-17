import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from eval import compare_verdicts as cv


def seed(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE verdicts(chunk_id, quote, metric, verdict, actual_value, reason)"
    )
    conn.executemany(
        "INSERT INTO verdicts VALUES (?, ?, 'operating_margin', ?, ?, ?)",
        [
            ("a", "first", "Met", 21, "in range"),
            ("a", "second", "Pending", None, "not filed"),
            ("b", "first", "Exceeded", 23, "above range"),
        ],
    )
    conn.commit()


GOLD = [
    {
        "chunk_id": "a",
        "quote": "second",
        "expected_verdict": "Missed",
        "actual_value": 19,
        "note": "below",
    },
    {
        "chunk_id": "a",
        "quote": "first",
        "verdict": "Met",
        "actual_value": 21,
        "reason": "in range",
    },
    {"chunk_id": "c", "quote": "first", "expected_verdict": "Met", "actual_value": 20},
]


def test_compare(capsys: pytest.CaptureFixture[str]) -> None:
    with closing(sqlite3.connect(":memory:")) as conn:
        seed(conn)
        report = cv.compare(GOLD, conn)
    assert report["accuracy"] == 1 / 3
    assert report["matched"] == 2
    assert report["missing_count"] == report["extra_count"] == 1
    assert report["confusion"]["Missed"]["Pending"] == 1
    assert report["confusion"]["Met"]["Met"] == 1
    assert report["mismatches"][0]["note"] == "below"
    cv.print_report(report)
    output = capsys.readouterr().out
    for text in (
        "second",
        "operating_margin",
        "Missed",
        "Pending",
        "19",
        "None",
        "not filed",
    ):
        assert text in output


def test_value_difference_preserves_verdict_accuracy() -> None:
    with closing(sqlite3.connect(":memory:")) as conn:
        seed(conn)
        report = cv.compare([dict(GOLD[1], actual_value=22)], conn)
    assert report["accuracy"] == 1
    assert report["mismatches"][0]["checker_actual_value"] == 21


def test_threshold(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    cv.DB_PATH.parent.mkdir()
    cv.GOLD.parent.mkdir()
    with closing(sqlite3.connect(cv.DB_PATH)) as conn:
        seed(conn)
    cv.GOLD.write_text("\n".join(map(json.dumps, GOLD[:2])), encoding="utf-8")
    assert cv.main(["--min-accuracy", "0.51"]) == 1
    assert json.loads(cv.OUTPUT.read_text(encoding="utf-8"))["accuracy"] == 0.5
    assert cv.main(["--min-accuracy", "0.5"]) == 0
    assert cv.main([]) == 0
