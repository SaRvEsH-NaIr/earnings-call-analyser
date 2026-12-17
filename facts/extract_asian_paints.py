"""Extract consolidated financial facts from Asian Paints quarterly results PDFs."""

from __future__ import annotations

import argparse
import logging
import re
from pathlib import Path

import pdfplumber

from facts.derive import (
    PBDIT_MARGIN_FORMULA,
    REVENUE_GROWTH_YOY_FORMULA,
    pbdit_margin,
    revenue_growth_yoy,
)
from facts.schema import Fact
from facts.utils import parse_number

logger = logging.getLogger(__name__)

_DATE_HEADER_RE = re.compile(r"\b(\d{2}\.\d{2}\.\d{4})\b")


def _find_consolidated_page(pdf: pdfplumber.PDF) -> tuple[int, pdfplumber.page.Page] | None:
    """Locate the page containing the Statement of Consolidated Financial Results."""
    for idx, page in enumerate(pdf.pages, start=1):
        text = page.extract_text() or ""
        if "Consolidated Financial Results" in text and "Revenue from operations" in text:
            return idx, page
    return None


_SECTION_HEADERS = {
    "income",
    "expenses",
    "tax expense",
    "other comprehensive income",
    "other comprehensive income (oci)",
}


def _split_multiline_table_rows(table: list[list[str | None]]) -> list[list[str]]:
    """Expand pdfplumber multi-line grouped cells into individual aligned rows."""
    expanded: list[list[str]] = []
    for row in table:
        if not row or len(row) < 3:
            continue
        col_lines = [(cell or "").splitlines() for cell in row]
        max_lines = max((len(lines) for lines in col_lines[1:]), default=0)
        if max_lines <= 1:
            expanded.append([" ".join((cell or "").split()) for cell in row])
            continue

        raw_labels = [line.strip() for line in col_lines[1] if line.strip()]
        labels = [
            lbl for lbl in raw_labels if lbl.lower().rstrip(":") not in _SECTION_HEADERS
        ]
        value_cols = [
            [line.strip() for line in lines if line.strip()] for lines in col_lines[2:]
        ]
        if labels and all(len(vc) == len(labels) for vc in value_cols if vc):
            for i, label in enumerate(labels):
                expanded_row = ["", label]
                for vc in value_cols:
                    expanded_row.append(vc[i] if i < len(vc) else "")
                expanded.append(expanded_row)
        else:
            expanded.append([" ".join((cell or "").split()) for cell in row])
    return expanded


def _find_quarter_columns(table: list[list[str | None]]) -> tuple[int, int] | None:
    """Return (current_quarter_col, prior_year_quarter_col) from the table header."""
    date_cols: list[tuple[int, str]] = []
    # Skip row 0 (merged title banner) and inspect structured column header rows
    for row in table[1:4]:
        for idx, cell in enumerate(row):
            if not cell:
                continue
            matches = _DATE_HEADER_RE.findall(cell)
            if len(matches) == 1:
                date_cols.append((idx, matches[0]))

    if not date_cols:
        return None

    # First date column is the current quarter ended (e.g. 30.06.2025)
    curr_idx, curr_date = date_cols[0]
    curr_day_month, curr_year = curr_date[:5], int(curr_date[6:])
    expected_prior = f"{curr_day_month}.{curr_year - 1}"

    for idx, dt in date_cols[1:]:
        if dt == expected_prior:
            return curr_idx, idx
    return None


def _find_year_columns(table: list[list[str | None]]) -> tuple[int, int] | None:
    """Return (current_year_col, prior_year_col) under 'Year Ended' when present."""
    year_ended_start: int | None = None
    for row in table[1:3]:
        for idx, cell in enumerate(row):
            if cell and "year ended" in cell.lower():
                year_ended_start = idx
                break
        if year_ended_start is not None:
            break

    if year_ended_start is None:
        return None

    year_cols: list[tuple[int, str]] = []
    for row in table[1:4]:
        for idx in range(year_ended_start, len(row)):
            cell = row[idx]
            if not cell:
                continue
            matches = _DATE_HEADER_RE.findall(cell)
            if len(matches) == 1:
                year_cols.append((idx, matches[0]))

    if len(year_cols) >= 2:
        return year_cols[0][0], year_cols[1][0]
    return None


def _lookup_row_value(rows: list[list[str]], label_substrings: tuple[str, ...], col_idx: int) -> float | None:
    """Find the first row matching any label substring and parse the target column."""
    for row in rows:
        if len(row) <= col_idx:
            continue
        label = row[1].lower() if len(row) > 1 else row[0].lower()
        if any(sub in label for sub in label_substrings):
            return parse_number(row[col_idx])
    return None


def _extract_period_facts(
    rows: list[list[str]],
    curr_col: int,
    prior_col: int,
    company: str,
    period: str,
    period_type: str,
    source_file: str,
    page_num: int,
) -> list[Fact]:
    """Extract revenue_growth_yoy and pbdit_margin for a pair of (current, prior) columns."""
    extracted: list[Fact] = []
    rev_curr = _lookup_row_value(rows, ("revenue from operations",), curr_col)
    rev_prior = _lookup_row_value(rows, ("revenue from operations",), prior_col)
    other_income = _lookup_row_value(rows, ("other income",), curr_col)
    finance_cost = _lookup_row_value(rows, ("finance costs", "finance cost"), curr_col)
    depreciation = _lookup_row_value(rows, ("depreciation and amortisation", "depreciation"), curr_col)
    pbt_before_assoc = _lookup_row_value(
        rows, ("profit before share of profit in associates",), curr_col
    )

    if rev_curr is not None and rev_prior is not None:
        extracted.append(
            Fact(
                company=company,
                period=period,
                period_type=period_type,  # type: ignore[arg-type]
                metric="revenue_growth_yoy",
                value=revenue_growth_yoy(rev_curr, rev_prior),
                unit="%",
                basis="consolidated",
                source_file=source_file,
                page=page_num,
                derived=True,
                formula=REVENUE_GROWTH_YOY_FORMULA,
            )
        )
    else:
        logger.warning(
            "Missing revenue_from_operations values (%s) on %s p.%d", period, source_file, page_num
        )

    if None not in (rev_curr, pbt_before_assoc, finance_cost, depreciation, other_income):
        margin = pbdit_margin(
            revenue_ops=rev_curr,  # type: ignore[arg-type]
            pbt=pbt_before_assoc,  # type: ignore[arg-type]
            finance_cost=finance_cost,  # type: ignore[arg-type]
            depreciation=depreciation,  # type: ignore[arg-type]
            other_income=other_income,  # type: ignore[arg-type]
            exceptional=0.0,
        )
        extracted.append(
            Fact(
                company=company,
                period=period,
                period_type=period_type,  # type: ignore[arg-type]
                metric="pbdit_margin",
                value=margin,
                unit="%",
                basis="consolidated",
                source_file=source_file,
                page=page_num,
                derived=True,
                formula=PBDIT_MARGIN_FORMULA,
            )
        )
    else:
        logger.warning(
            "Missing PBDIT components (%s) on %s p.%d", period, source_file, page_num
        )

    return extracted


def extract(pdf_path: str | Path, company: str = "asian_paints", period: str = "") -> list[Fact]:
    """Extract quarterly (and for Q4, full-year) consolidated facts from Asian Paints results."""
    path = Path(pdf_path)
    source_file = str(path.as_posix())
    facts: list[Fact] = []

    with pdfplumber.open(path) as pdf:
        located = _find_consolidated_page(pdf)
        if located is None:
            logger.warning("Could not locate Consolidated Financial Results page in %s", source_file)
            return facts

        page_num, page = located
        tables = page.extract_tables()
        if not tables:
            logger.warning("No tables found on consolidated page %d of %s", page_num, source_file)
            return facts

        table = tables[0]
        rows = _split_multiline_table_rows(table)

        cols = _find_quarter_columns(table)
        if cols is None:
            logger.warning("Could not locate quarter date columns on %s p.%d", source_file, page_num)
        else:
            facts.extend(
                _extract_period_facts(
                    rows,
                    curr_col=cols[0],
                    prior_col=cols[1],
                    company=company,
                    period=period,
                    period_type="quarter",
                    source_file=source_file,
                    page_num=page_num,
                )
            )

        if period.endswith("_Q4"):
            yr_cols = _find_year_columns(table)
            if yr_cols is None:
                logger.warning("Could not locate Year Ended columns on %s p.%d", source_file, page_num)
            else:
                fy_period = period.split("_")[0]
                facts.extend(
                    _extract_period_facts(
                        rows,
                        curr_col=yr_cols[0],
                        prior_col=yr_cols[1],
                        company=company,
                        period=fy_period,
                        period_type="full_year",
                        source_file=source_file,
                        page_num=page_num,
                    )
                )

    return facts


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract facts from an Asian Paints results PDF.")
    parser.add_argument("pdf_path", type=Path, help="Path to results.pdf.")
    parser.add_argument("--company", default="asian_paints")
    parser.add_argument("--period", required=True, help="Period identifier (e.g. FY26_Q1).")
    args = parser.parse_args()

    for fact in extract(args.pdf_path, company=args.company, period=args.period):
        print(f"{fact.company} {fact.period} {fact.metric} {fact.value} {fact.unit} (p.{fact.page})")


if __name__ == "__main__":
    main()
