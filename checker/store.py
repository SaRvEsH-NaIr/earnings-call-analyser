"""Persist a verdict per chunk and verbatim quote."""

import argparse
import hashlib
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import get_args

from checker.verdict import Outcome, Verdict, check_claim
from claims.models import Claim, rows
from facts.schema import get_conn

DDL = """
CREATE TABLE IF NOT EXISTS verdicts (
    chunk_id TEXT NOT NULL,
    quote_hash TEXT NOT NULL,
    company TEXT NOT NULL,
    metric TEXT NOT NULL,
    comparison TEXT NOT NULL,
    low REAL, high REAL, period TEXT, period_type TEXT, basis TEXT NOT NULL,
    verdict TEXT NOT NULL, reason TEXT NOT NULL,
    actual_value REAL, actual_period TEXT, actual_basis TEXT,
    fact_source_file TEXT, fact_page INTEGER,
    alt_basis_value REAL, alt_basis_verdict TEXT,
    latest_quarter_value REAL, latest_quarter_period TEXT,
    quote TEXT NOT NULL, speaker TEXT NOT NULL, page INTEGER NOT NULL,
    call_quarter TEXT NOT NULL,
    PRIMARY KEY (chunk_id, quote_hash)
)
"""

# Column names come exclusively from the two models.
FIELDS = tuple(Claim.model_fields | Verdict.model_fields)
UPSERT = f"""
INSERT INTO verdicts (chunk_id, quote_hash, {", ".join(FIELDS)})
VALUES (:chunk_id, :quote_hash, {", ".join(":" + name for name in FIELDS)})
ON CONFLICT(chunk_id, quote_hash) DO UPDATE SET
{", ".join(f"{name}=excluded.{name}" for name in FIELDS)}
"""


def run_all(claims_path: str | Path, *, db_path: Path | None = None) -> None:
    results = {}
    with closing(get_conn(db_path)) as conn, conn:
        conn.execute(DDL)
        for row in rows(Path(claims_path)):
            claim = Claim.model_validate(row)
            result = check_claim(claim, conn)
            digest = hashlib.sha256(claim.quote.encode("utf-8")).hexdigest()
            identity = (row["chunk_id"], digest)
            conn.execute(
                UPSERT,
                {
                    "chunk_id": row["chunk_id"],
                    "quote_hash": digest,
                    **claim.model_dump(),
                    **result.model_dump(),
                },
            )
            results[identity] = result.verdict

    counts = Counter(results.values())
    print(f"{'Verdict':<15} {'Claims':>6}")
    for name in get_args(Outcome):
        print(f"{name:<15} {counts[name]:>6}")
    print(f"{'Total':<15} {len(results):>6}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("claims", type=Path)
    run_all(parser.parse_args().claims)
