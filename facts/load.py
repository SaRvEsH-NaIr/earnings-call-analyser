"""Load extracted financial facts into SQLite with idempotent upserts."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from facts.extract_asian_paints import extract as extract_asian_paints
from facts.extract_infosys import extract as extract_infosys
from facts.schema import DB_PATH, Fact, get_conn

logger = logging.getLogger(__name__)

UPSERT_SQL = """
INSERT INTO facts (
    company, period, period_type, metric, value, unit, basis,
    source_file, page, derived, formula
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(company, period, metric, basis) DO UPDATE SET
    period_type = excluded.period_type,
    value = excluded.value,
    unit = excluded.unit,
    source_file = excluded.source_file,
    page = excluded.page,
    derived = excluded.derived,
    formula = excluded.formula
"""


def upsert_facts(facts: list[Fact], db_path: Path | None = None) -> int:
    """Upsert validated Fact rows into SQLite and return total row count."""
    conn = get_conn(db_path=db_path)
    try:
        rows = [
            (
                f.company,
                f.period,
                f.period_type,
                f.metric,
                f.value,
                f.unit,
                f.basis,
                f.source_file,
                f.page,
                int(f.derived),
                f.formula,
            )
            for f in facts
        ]
        conn.executemany(UPSERT_SQL, rows)
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        return int(count)
    finally:
        conn.close()


def load_facts(
    data_dir: Path = Path("data"),
    quarters: list[str] | None = None,
    db_path: Path | None = None,
) -> dict[tuple[str, str], list[Fact]]:
    """Extract and upsert facts for Infosys and Asian Paints across selected quarters."""
    target_quarters = set(quarters) if quarters else None
    all_facts: list[Fact] = []
    grouped: dict[tuple[str, str], list[Fact]] = {}

    extractors = [
        ("infosys", "fact_sheet.pdf", extract_infosys),
        ("asian_paints", "results.pdf", extract_asian_paints),
    ]

    for company, filename, extractor in extractors:
        company_dir = data_dir / company
        if not company_dir.exists():
            continue
        for quarter_dir in sorted(company_dir.iterdir()):
            if not quarter_dir.is_dir():
                continue
            period = quarter_dir.name
            if target_quarters is not None and period not in target_quarters:
                continue
            pdf_path = quarter_dir / filename
            if not pdf_path.exists():
                logger.warning("Missing %s", pdf_path)
                continue
            extracted = extractor(pdf_path, company=company, period=period)
            grouped[(company, period)] = extracted
            all_facts.extend(extracted)

    total_rows = upsert_facts(all_facts, db_path=db_path)

    min_expected = {"infosys": 4, "asian_paints": 2}
    print("\n=== COMPLETENESS REPORT ===")
    for (company, period), items in sorted(grouped.items()):
        q_items = [f for f in items if f.period_type == "quarter"]
        fy_items = [f for f in items if f.period_type == "full_year"]
        status = "OK" if len(q_items) >= min_expected[company] else "INCOMPLETE"
        fy_note = f" + {len(fy_items)} full_year" if fy_items else ""
        summary = ", ".join(f"{f.period}:{f.metric}={f.value}{f.unit}" for f in items)
        print(f"[{status:10s}] {company:12s} {period}: {len(q_items)} quarter{fy_note} -> {summary}")
    print(f"Total rows in {db_path or DB_PATH}: {total_rows}")
    return grouped


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description="Extract and load financial facts into SQLite.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument(
        "--quarters",
        nargs="*",
        default=None,
        help="Optional quarter directories to load (defaults to all quarters under data_dir).",
    )
    parser.add_argument("--db-path", type=Path, default=DB_PATH)
    args = parser.parse_args()

    quarters = args.quarters if args.quarters else None
    load_facts(data_dir=args.data_dir, quarters=quarters, db_path=args.db_path)


if __name__ == "__main__":
    main()
