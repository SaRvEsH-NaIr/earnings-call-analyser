"""Evaluate guidance against reported facts without modifying the database."""

import sqlite3
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel

from claims.models import Claim
from facts.schema import HIGHER_IS_BETTER

# Inclusive absolute tolerance in the metric's units (percentage points or USD millions).
APPROX_TOLERANCE = 0.5
Outcome = Literal["Met", "Exceeded", "Missed", "Pending", "Cant_verify"]


class Verdict(BaseModel):
    verdict: Outcome
    reason: str
    actual_value: float | None = None
    actual_period: str | None = None
    actual_basis: str | None = None
    fact_source_file: str | None = None
    fact_page: int | None = None
    alt_basis_value: float | None = None
    alt_basis_verdict: str | None = None
    latest_quarter_value: float | None = None
    latest_quarter_period: str | None = None
    quote: str
    speaker: str
    page: int
    call_quarter: str


def _compare(claim: Claim, value: float) -> tuple[Outcome, str]:
    v = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    higher = HIGHER_IS_BETTER[claim.metric]
    if claim.comparison in ("at_least", "at_most"):
        target = claim.low if claim.comparison == "at_least" else claim.high
        assert target is not None
        minimum = (claim.comparison == "at_least") == higher
        threshold = Decimal(str(target))
        met = v >= threshold if minimum else v <= threshold
        return (
            "Met" if met else "Missed"
        ), f"{v} vs {'minimum' if minimum else 'maximum'} {target}"

    if claim.comparison == "none":
        return "Cant_verify", "no numeric comparison"
    assert claim.low is not None and claim.high is not None
    low, high = Decimal(str(claim.low)), Decimal(str(claim.high))
    if claim.comparison == "approx":
        tolerance = Decimal(str(APPROX_TOLERANCE))
        low, high = low - tolerance, low + tolerance
    if low <= v <= high:
        return "Met", f"{v} within {low} to {high}"
    above = v > high
    result = "Exceeded" if above == higher else "Missed"
    return result, f"{v} {'above' if above else 'below'} {low} to {high}"


def check_claim(claim: Claim, conn: sqlite3.Connection) -> Verdict:
    display = claim.model_dump(include={"quote", "speaker", "page", "call_quarter"})
    if claim.metric == "none":
        return Verdict(
            **display, verdict="Cant_verify", reason="qualitative / no tracked metric"
        )
    if not claim.period:
        return Verdict(
            **display, verdict="Cant_verify", reason="no data for this period"
        )

    basis = "consolidated" if claim.basis == "unspecified" else claim.basis
    # The facts loader stores consolidated constant-currency growth separately.
    if claim.metric == "revenue_growth_cc_yoy" and basis == "consolidated":
        basis = "consolidated_cc"
    facts = {
        name: (value, source, page)
        for name, value, source, page in conn.execute(
            """SELECT basis, value, source_file, page FROM facts
               WHERE company=? AND period=? AND metric=? AND basis IN (?, 'consolidated_adjusted')""",
            (claim.company, claim.period, claim.metric, basis),
        )
    }
    if claim.basis == "unspecified" and "consolidated_adjusted" in facts:
        adjusted = facts["consolidated_adjusted"][0]
        display["alt_basis_value"] = adjusted
        display["alt_basis_verdict"] = _compare(claim, adjusted)[0]

    if basis in facts:
        value, source, page = facts[basis]
        outcome, reason = _compare(claim, value)
        return Verdict(
            **display,
            verdict=outcome,
            reason=reason,
            actual_value=value,
            actual_period=claim.period,
            actual_basis=basis,
            fact_source_file=source,
            fact_page=page,
        )
    if claim.period_type == "full_year":
        latest = conn.execute(
            """SELECT period, value FROM facts
               WHERE company=? AND metric=? AND basis=? AND period_type='quarter'
                 AND period IN (?, ?, ?, ?) ORDER BY period DESC LIMIT 1""",
            (
                claim.company,
                claim.metric,
                basis,
                *(f"{claim.period}_Q{i}" for i in range(1, 5)),
            ),
        ).fetchone()
        if latest:
            display["latest_quarter_period"], display["latest_quarter_value"] = latest
        return Verdict(
            **display, verdict="Pending", reason="full-year result not yet filed"
        )
    return Verdict(**display, verdict="Cant_verify", reason="no data for this period")
