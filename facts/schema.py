"""SQLite schema, metric definitions, and Pydantic Fact model."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

DB_PATH = Path("db/facts.sqlite")

DDL = """
CREATE TABLE IF NOT EXISTS facts (
    company      TEXT NOT NULL,
    period       TEXT NOT NULL,        -- 'FY26_Q1' or 'FY26' for full year
    period_type  TEXT NOT NULL CHECK (period_type IN ('quarter', 'full_year')),
    metric       TEXT NOT NULL,
    value        REAL NOT NULL,
    unit         TEXT NOT NULL,        -- '%', 'USD_mn', 'INR_cr', 'count'
    basis        TEXT NOT NULL,        -- 'consolidated', 'standalone', 'consolidated_cc', 'consolidated_adjusted'
    source_file  TEXT NOT NULL,
    page         INTEGER NOT NULL,
    derived      INTEGER NOT NULL DEFAULT 0,
    formula      TEXT,                 -- filled when derived = 1
    PRIMARY KEY (company, period, metric, basis)
);
"""

METRICS: dict[str, str] = {
    "revenue_growth_cc_yoy": "%",
    "operating_margin": "%",
    "attrition_ltm": "%",
    "free_cash_flow": "USD_mn",
    "revenue_growth_yoy": "%",
    "pbdit_margin": "%",
}

HIGHER_IS_BETTER: dict[str, bool] = {
    "revenue_growth_cc_yoy": True,
    "operating_margin": True,
    "attrition_ltm": False,
    "free_cash_flow": True,
    "revenue_growth_yoy": True,
    "pbdit_margin": True,
}

PLAUSIBILITY_RANGES: dict[str, tuple[float, float]] = {
    "revenue_growth_cc_yoy": (-30.0, 50.0),
    "revenue_growth_yoy": (-30.0, 50.0),
    "operating_margin": (5.0, 40.0),
    "pbdit_margin": (5.0, 40.0),
    "attrition_ltm": (2.0, 40.0),
    "free_cash_flow": (100.0, 10000.0),
}

# Labels as printed in the PDFs -> fixed metric name.
LABEL_TO_METRIC: dict[str, str] = {
    "operating margin": "operating_margin",
    "operating margin %": "operating_margin",
    "operating profit margin": "operating_margin",
    "voluntary attrition % (ltm - it services)": "attrition_ltm",
    "voluntary attrition": "attrition_ltm",
    "free cash flow": "free_cash_flow",
    "free cash flow (1)": "free_cash_flow",
    "fcf": "free_cash_flow",
    "fcf(1)(2)": "free_cash_flow",
    "yoy cc growth": "revenue_growth_cc_yoy",
    "revenue growth cc yoy": "revenue_growth_cc_yoy",
}


class Fact(BaseModel):
    """Validated financial fact extracted from a results filing or fact sheet."""

    company: str
    period: str
    period_type: Literal["quarter", "full_year"] = "quarter"
    metric: str
    value: float
    unit: str
    basis: Literal["consolidated", "standalone", "consolidated_cc", "consolidated_adjusted"]
    source_file: str
    page: int = Field(ge=1)
    derived: bool = False
    formula: str | None = None

    @model_validator(mode="after")
    def _validate_metric_and_unit(self) -> Fact:
        if self.metric not in METRICS:
            raise ValueError(f"Unknown metric: {self.metric!r}")
        expected_unit = METRICS[self.metric]
        if self.unit != expected_unit:
            raise ValueError(
                f"Metric {self.metric!r} expects unit {expected_unit!r}, got {self.unit!r}"
            )
        low, high = PLAUSIBILITY_RANGES[self.metric]
        if not (low <= self.value <= high):
            raise ValueError(
                f"Metric {self.metric!r} value {self.value} outside plausible range [{low}, {high}]"
            )
        if self.derived and not self.formula:
            raise ValueError("Derived facts must provide a formula.")
        return self


def map_label_to_metric(label: str) -> str | None:
    """Map a printed PDF row/card label to a canonical metric name, or None if unknown."""
    normalized = " ".join(label.strip().lower().split())
    if normalized in LABEL_TO_METRIC:
        return LABEL_TO_METRIC[normalized]
    # Strip trailing footnote markers like (1) or *
    stripped = normalized.rstrip("*").strip()
    if stripped in LABEL_TO_METRIC:
        return LABEL_TO_METRIC[stripped]
    return None


def get_conn(db_path: Path | None = None) -> sqlite3.Connection:
    """Ensure SQLite database and facts table exist and return a connection."""
    target = db_path or DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.execute(DDL)
    conn.commit()
    return conn


if __name__ == "__main__":
    connection = get_conn()
    connection.close()
    print(f"Initialized {DB_PATH}")
