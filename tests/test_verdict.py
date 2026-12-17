import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from checker.store import run_all
from checker.verdict import check_claim
from claims.models import Claim, append
from facts.schema import DDL, HIGHER_IS_BETTER, METRICS


def guidance(**changes: object) -> Claim:
    return Claim.model_validate(
        {
            "company": "infosys",
            "call_quarter": "FY26_Q1",
            "speaker": "CEO",
            "quote": "We expect margins between 20 and 22 percent.",
            "page": 3,
            "metric": "operating_margin",
            "comparison": "range",
            "low": 20,
            "high": 22,
            "period": "FY26",
            "period_type": "full_year",
            **changes,
        }
    )


def seed(conn: sqlite3.Connection) -> None:
    conn.execute(DDL)
    conn.executemany(
        """INSERT INTO facts(company,period,period_type,metric,value,unit,basis,source_file,page)
           VALUES (?, ?, ?, ?, ?, '%', ?, 'results.pdf', 7)""",
        [
            ("infosys", "FY26", "full_year", "operating_margin", 19.94, "consolidated"),
            (
                "infosys",
                "FY26",
                "full_year",
                "operating_margin",
                21,
                "consolidated_adjusted",
            ),
            ("infosys", "FY26", "full_year", "attrition_ltm", 15, "consolidated"),
            (
                "infosys",
                "FY27_Q2",
                "quarter",
                "operating_margin",
                21.37,
                "consolidated",
            ),
            ("infosys", "FY27_Q1", "quarter", "operating_margin", 20, "consolidated"),
            (
                "infosys",
                "FY27_Q3",
                "quarter",
                "operating_margin",
                22,
                "consolidated_adjusted",
            ),
            ("infosys", "FY27_Q4", "quarter", "attrition_ltm", 13, "consolidated"),
            ("other", "FY27_Q4", "quarter", "operating_margin", 18, "consolidated"),
        ],
    )
    conn.commit()


@pytest.fixture
def conn() -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(":memory:")) as db:
        seed(db)
        yield db


@pytest.mark.parametrize(
    "comparison,low,high,value,expected",
    [
        ("range", 20, 22, 20, "Met"),
        ("range", 20, 22, 22, "Met"),
        ("range", 20, 22, 22.04, "Met"),
        ("range", 20, 22, 22.05, "Exceeded"),
        ("range", 20, 22, 19.95, "Met"),
        ("range", 20, 22, 19.94, "Missed"),
        ("at_least", 20, None, 20, "Met"),
        ("at_least", 20, None, 24, "Met"),
        ("at_least", 20, None, 19, "Missed"),
        ("at_most", None, 22, 22, "Met"),
        ("at_most", None, 22, 21, "Met"),
        ("at_most", None, 22, 23, "Missed"),
        ("approx", 20, 20, 19.5, "Met"),
        ("approx", 20, 20, 20.5, "Met"),
        ("approx", 20, 20, 20.1, "Met"),
        ("approx", 20, 20, 20.6, "Exceeded"),
        ("approx", 20, 20, 19.4, "Missed"),
    ],
)
def test_comparison(
    conn: sqlite3.Connection,
    comparison: str,
    low: float | None,
    high: float | None,
    value: float,
    expected: str,
) -> None:
    conn.execute(
        "UPDATE facts SET value=? WHERE period='FY26' AND basis='consolidated'",
        (value,),
    )
    result = check_claim(guidance(comparison=comparison, low=low, high=high), conn)
    assert result.verdict == expected
    assert result.actual_value == value


@pytest.mark.parametrize(
    "comparison,low,high,expected",
    [
        ("range", 16, 18, "Exceeded"),
        ("range", 12, 14, "Missed"),
        ("at_least", 16, None, "Met"),
        ("at_least", 14, None, "Missed"),
        ("at_most", None, 14, "Met"),
        ("at_most", None, 16, "Missed"),
        ("approx", 16, 16, "Exceeded"),
        ("approx", 14, 14, "Missed"),
    ],
)
def test_attrition(
    conn: sqlite3.Connection,
    comparison: str,
    low: float | None,
    high: float | None,
    expected: str,
) -> None:
    assert HIGHER_IS_BETTER.keys() == METRICS.keys()
    claim = guidance(metric="attrition_ltm", comparison=comparison, low=low, high=high)
    assert check_claim(claim, conn).verdict == expected


@pytest.mark.parametrize("basis", ["unspecified", "consolidated"])
def test_constant_currency_basis(conn: sqlite3.Connection, basis: str) -> None:
    conn.executemany(
        """INSERT INTO facts(company, period, period_type, metric, value, unit, basis, source_file, page)
           VALUES ('infosys', ?, ?, 'revenue_growth_cc_yoy', ?, '%', ?, 'fact_sheet.pdf', 1)""",
        [
            ("FY26", "full_year", 3.1, "consolidated_cc"),
            ("FY26", "full_year", 2.9, "consolidated"),
            ("FY27_Q2", "quarter", 1.5, "consolidated_cc"),
        ],
    )
    claim = guidance(metric="revenue_growth_cc_yoy", basis=basis, low=1, high=3)
    annual = check_claim(claim, conn)
    assert annual.verdict == "Exceeded"
    assert (annual.actual_basis, annual.actual_value) == ("consolidated_cc", 3.1)
    pending = check_claim(claim.model_copy(update={"period": "FY27"}), conn)
    assert pending.verdict == "Pending"
    assert (pending.latest_quarter_period, pending.latest_quarter_value) == (
        "FY27_Q2",
        1.5,
    )
    quarter = claim.model_copy(update={"period": "FY27_Q2", "period_type": "quarter"})
    assert check_claim(quarter, conn).verdict == "Met"
    adjusted = claim.model_copy(update={"basis": "consolidated_adjusted"})
    assert check_claim(adjusted, conn).verdict == "Pending"


def test_pending(conn: sqlite3.Connection) -> None:
    result = check_claim(guidance(period="FY27"), conn)
    assert (result.verdict, result.reason) == (
        "Pending",
        "full-year result not yet filed",
    )
    assert (result.latest_quarter_period, result.latest_quarter_value) == (
        "FY27_Q2",
        21.37,
    )
    assert result.actual_value is None
    empty = check_claim(guidance(period="FY28"), conn)
    assert empty.verdict == "Pending" and empty.latest_quarter_value is None


@pytest.mark.parametrize(
    "period,kind", [(None, None), (None, "full_year"), ("FY27_Q4", "quarter")]
)
def test_missing(
    conn: sqlite3.Connection, period: str | None, kind: str | None
) -> None:
    result = check_claim(guidance(period=period, period_type=kind), conn)
    assert (result.verdict, result.reason) == ("Cant_verify", "no data for this period")


def test_qualitative(conn: sqlite3.Connection) -> None:
    result = check_claim(
        guidance(metric="none", comparison="none", low=None, high=None), conn
    )
    assert (result.verdict, result.reason) == (
        "Cant_verify",
        "qualitative / no tracked metric",
    )


def test_bases(conn: sqlite3.Connection) -> None:
    result = check_claim(guidance(), conn)
    assert (result.verdict, result.actual_basis, result.actual_period) == (
        "Missed",
        "consolidated",
        "FY26",
    )
    assert (result.alt_basis_value, result.alt_basis_verdict) == (21, "Met")
    assert (result.fact_source_file, result.fact_page, result.page) == (
        "results.pdf",
        7,
        3,
    )
    adjusted = check_claim(guidance(basis="consolidated_adjusted"), conn)
    assert adjusted.verdict == "Met" and adjusted.alt_basis_value is None
    assert check_claim(guidance(basis="consolidated"), conn).alt_basis_verdict is None


def test_upsert(tmp_path: Path) -> None:
    db = tmp_path / "test.sqlite"
    path = tmp_path / "claims.jsonl"
    with closing(sqlite3.connect(db)) as connection:
        seed(connection)
        for cid, quote in [("one", "a"), ("one", "b"), ("two", "a")]:
            append(path, {"chunk_id": cid, **guidance(quote=quote).model_dump()})
        run_all(path, db_path=db)
        connection.execute("UPDATE facts SET value=23 WHERE basis='consolidated'")
        connection.commit()
        run_all(path, db_path=db)
        assert (
            connection.execute("SELECT verdict FROM verdicts").fetchall()
            == [("Exceeded",)] * 3
        )
