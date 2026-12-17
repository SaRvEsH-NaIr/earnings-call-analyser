"""Claim validation and shared JSONL conventions."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, model_validator

from facts.schema import METRICS

MetricName = Literal[*METRICS, "none"]
Comparison = Literal["range", "at_least", "at_most", "approx", "none"]
Basis = Literal["consolidated", "consolidated_adjusted", "unspecified"]
PeriodType = Literal["quarter", "full_year"]

RAW = Path("eval/claims_llm_raw.jsonl")
GOLD = Path("eval/claims_gold.jsonl")
NO_CLAIMS = Path("eval/no_claims.jsonl")


class Claim(BaseModel):
    company: str
    call_quarter: str
    metric: MetricName
    comparison: Comparison
    low: float | None
    high: float | None
    period: str | None
    period_type: PeriodType | None
    basis: Basis = "unspecified"
    speaker: str
    page: int
    quote: str

    @model_validator(mode="after")
    def validate_bounds(self) -> Self:
        if self.metric == "none" and (
            self.comparison != "none" or self.low is not None or self.high is not None
        ):
            raise ValueError(
                "An untracked claim requires comparison none and null bounds"
            )
        if self.comparison in ("range", "at_least") and self.low is None:
            raise ValueError(f"{self.comparison} requires low")
        if self.comparison in ("range", "at_most") and self.high is None:
            raise ValueError(f"{self.comparison} requires high")
        if self.comparison == "approx" and (self.low is None or self.low != self.high):
            raise ValueError("approx requires equal numeric bounds")
        return self


def rows(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def append(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def key(row: dict) -> tuple[str, str]:
    return row["chunk_id"], row["quote"]
