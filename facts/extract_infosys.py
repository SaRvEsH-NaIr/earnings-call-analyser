"""Extract core metrics from Infosys quarterly Fact Sheet PDFs."""

from __future__ import annotations

import argparse
import logging
import re
from pathlib import Path

import pdfplumber
import pymupdf

from facts.schema import Fact, map_label_to_metric
from facts.utils import parse_number

logger = logging.getLogger(__name__)

_YOY_CC_CARD_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*%\s*(?:Q[1-4]\s+)?YoY\s+CC\s+Growth",
    re.IGNORECASE,
)
_FY_CC_CARD_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*%\s*FY\s+\d+(?:\.\d+)?%\s*Q4\s+YoY\s+CC\s+Growth",
    re.IGNORECASE,
)
_FY_FCF_CARD_RE = re.compile(
    r"\$(\d+(?:\.\d+)?)\s*Bn\s+FY\s+\$\d+(?:\.\d+)?\s*Bn\s+Q4\s+Free\s+Cash\s+Flow",
    re.IGNORECASE,
)


def _group_words_into_rows(page: pymupdf.Page, y_tolerance: float = 5.0) -> list[str]:
    """Reconstruct visual rows sorted top-to-bottom, left-to-right from PyMuPDF words."""
    words = page.get_text("words")
    if not words:
        return []

    sorted_words = sorted(words, key=lambda w: (w[1], w[0]))
    row_groups: list[list[tuple[float, float, str]]] = []

    for x0, y0, _x1, _y1, word, *_ in sorted_words:
        if not row_groups or abs(y0 - row_groups[-1][0][1]) > y_tolerance:
            row_groups.append([(x0, y0, word)])
        else:
            row_groups[-1].append((x0, y0, word))

    return [
        " ".join(word for _x0, _y0, word in sorted(group, key=lambda item: item[0]))
        for group in row_groups
    ]


def _extract_page1_metrics(
    pdf: pdfplumber.PDF,
    pymupdf_page: pymupdf.Page,
    company: str,
    period: str,
    source_file: str,
) -> list[Fact]:
    """Extract quarterly YoY CC revenue growth and (for Q4) full-year CC growth & FCF."""
    facts: list[Fact] = []
    q_cc_fact: Fact | None = None

    # Prefer the structured Revenues by Client Geography Total row (CC column under YoY Growth).
    for table in pdf.pages[0].extract_tables():
        header_idx: int | None = None
        cc_col_idx: int | None = None
        for r_idx, row in enumerate(table):
            cells = [" ".join((c or "").split()) for c in row]
            if "CC" in cells and "Reported" in cells:
                header_idx = r_idx
                cc_col_idx = len(cells) - 1 - cells[::-1].index("CC")
                break
        if header_idx is not None and cc_col_idx is not None:
            for row in table[header_idx + 1 :]:
                label = " ".join((row[0] or "").split()).lower()
                if label == "total" and cc_col_idx < len(row):
                    val = parse_number(row[cc_col_idx])
                    if val is not None:
                        q_cc_fact = Fact(
                            company=company,
                            period=period,
                            period_type="quarter",
                            metric="revenue_growth_cc_yoy",
                            value=val,
                            unit="%",
                            basis="consolidated_cc",
                            source_file=source_file,
                            page=1,
                        )
                        break
        if q_cc_fact is not None:
            break

    page_text = pymupdf_page.get_text()
    if q_cc_fact is None:
        match = _YOY_CC_CARD_RE.search(page_text)
        if match:
            val = parse_number(match.group(1))
            if val is not None:
                q_cc_fact = Fact(
                    company=company,
                    period=period,
                    period_type="quarter",
                    metric="revenue_growth_cc_yoy",
                    value=val,
                    unit="%",
                    basis="consolidated_cc",
                    source_file=source_file,
                    page=1,
                )

    if q_cc_fact is not None:
        facts.append(q_cc_fact)
    else:
        logger.warning("Could not extract revenue_growth_cc_yoy from %s p.1", source_file)

    # For Q4 Fact Sheets, extract full-year headline CC growth and FCF from Page 1 cards.
    if period.endswith("_Q4"):
        fy_period = period.split("_")[0]
        fy_cc = _FY_CC_CARD_RE.search(page_text)
        if fy_cc and (val := parse_number(fy_cc.group(1))) is not None:
            facts.append(
                Fact(
                    company=company,
                    period=fy_period,
                    period_type="full_year",
                    metric="revenue_growth_cc_yoy",
                    value=val,
                    unit="%",
                    basis="consolidated_cc",
                    source_file=source_file,
                    page=1,
                )
            )
        else:
            logger.warning("Could not extract full-year revenue_growth_cc_yoy from %s p.1", source_file)

        fy_fcf = _FY_FCF_CARD_RE.search(page_text)
        if fy_fcf and (val_bn := parse_number(fy_fcf.group(1))) is not None:
            facts.append(
                Fact(
                    company=company,
                    period=fy_period,
                    period_type="full_year",
                    metric="free_cash_flow",
                    value=round(val_bn * 1000.0, 2),
                    unit="USD_mn",
                    basis="consolidated",
                    source_file=source_file,
                    page=1,
                )
            )
        else:
            logger.warning("Could not extract full-year free_cash_flow from %s p.1", source_file)

    return facts


def _extract_page2_metrics(
    pymupdf_page: pymupdf.Page,
    company: str,
    period: str,
    source_file: str,
) -> list[Fact]:
    """Extract LTM attrition (%) and Free Cash Flow (USD mn) from Fact Sheet Page 2."""
    rows = _group_words_into_rows(pymupdf_page)
    facts: list[Fact] = []
    seen_metrics: set[str] = set()
    currency_unit: str | None = None

    for row_text in rows:
        lower = row_text.lower()
        if "in us $ million" in lower or "in us$ million" in lower:
            currency_unit = "USD_mn"
            continue
        if "in ₹ crore" in lower or "in rs. crore" in lower:
            currency_unit = "INR_cr"
            continue

        metric: str | None = None
        for label_candidate, mapped in (
            ("voluntary attrition % (ltm - it services)", "attrition_ltm"),
            ("voluntary attrition", "attrition_ltm"),
            ("free cash flow", "free_cash_flow"),
            ("fcf", "free_cash_flow"),
        ):
            if label_candidate in lower:
                metric = mapped
                break

        if metric is None or metric in seen_metrics:
            continue
        if metric == "free_cash_flow" and currency_unit != "USD_mn":
            continue

        cleaned_row = re.sub(r"\(\d+\)", " ", row_text)
        tokens = re.findall(r"\(?-?[\d,]+(?:\.\d+)?\)?%?", cleaned_row)
        val = parse_number(tokens[0]) if tokens else None
        if val is None:
            logger.warning("Could not parse %s on %s p.2 row: %r", metric, source_file, row_text)
            continue

        unit = "%" if metric == "attrition_ltm" else "USD_mn"
        facts.append(
            Fact(
                company=company,
                period=period,
                period_type="quarter",
                metric=metric,
                value=val,
                unit=unit,
                basis="consolidated",
                source_file=source_file,
                page=2,
            )
        )
        seen_metrics.add(metric)

    for expected in ("attrition_ltm", "free_cash_flow"):
        if expected not in seen_metrics:
            logger.warning("Missing %s on %s p.2", expected, source_file)

    return facts


def _extract_pnl_margins(
    doc: pymupdf.Document,
    company: str,
    period: str,
    source_file: str,
) -> list[Fact]:
    """Extract Reported and Adjusted Operating Margin (%) for quarter and (Q4) full year.

    Uses PyMuPDF word-row grouping across Pages 3..N and tracks the section heading
    ("for three months ended" vs "for year ended") and currency ("In US $ million") so
    six/nine-month cumulative tables are never confused with quarterly/full-year figures.
    """
    facts: list[Fact] = []
    seen_keys: set[tuple[str, str]] = set()
    fy_period = period.split("_")[0] if period.endswith("_Q4") else None

    for page_idx in range(2, len(doc)):
        page_num = page_idx + 1
        rows = _group_words_into_rows(doc[page_idx])
        section_kind: str | None = None  # "quarter" | "full_year" | "ignore"
        is_reconciliation = False
        is_usd = False

        for row_text in rows:
            lower = row_text.lower()

            if "comprehensive income" in lower or "reconciliation of reported ifrs" in lower:
                is_reconciliation = "reconciliation" in lower
                if "three months ended" in lower:
                    section_kind = "quarter"
                elif "year ended" in lower:
                    section_kind = "full_year" if fy_period else "ignore"
                elif "six months ended" in lower or "nine months ended" in lower:
                    section_kind = "ignore"
                is_usd = False
                continue

            if "for three months ended" in lower:
                section_kind = "quarter"
                continue
            if "for year ended" in lower:
                section_kind = "full_year" if fy_period else "ignore"
                continue
            if "for six months ended" in lower or "for nine months ended" in lower:
                section_kind = "ignore"
                continue

            if "in us $ million" in lower or "in us$ million" in lower:
                is_usd = True
                continue
            if "in ₹ crore" in lower or "in rs. crore" in lower:
                is_usd = False
                continue

            if section_kind not in {"quarter", "full_year"} or not is_usd:
                continue

            target_period = period if section_kind == "quarter" else fy_period
            if not target_period:
                continue

            # Standard P&L row: "Operating Margin % <curr> <prior> ..."
            if not is_reconciliation:
                label_part = re.split(r"\s+-?\d", row_text, maxsplit=1)[0]
                if map_label_to_metric(label_part) == "operating_margin":
                    key = (target_period, "consolidated")
                    if key in seen_keys:
                        continue
                    tokens = re.findall(r"-?\d+(?:\.\d+)?%?", row_text[len(label_part) :])
                    val = parse_number(tokens[0]) if tokens else None
                    if val is not None:
                        facts.append(
                            Fact(
                                company=company,
                                period=target_period,
                                period_type=section_kind,  # type: ignore[arg-type]
                                metric="operating_margin",
                                value=val,
                                unit="%",
                                basis="consolidated",
                                source_file=source_file,
                                page=page_num,
                            )
                        )
                        seen_keys.add(key)
                continue

            # Reconciliation table layouts:
            # Q3 layout: "Operating Margin % 18.4 2.8 21.2 21.3" (3rd number = Adjusted non-IFRS)
            # Q4 layout: "Adjusted non-IFRS 4,228 21.0 4,071 21.1" (2nd number = Adjusted Margin %)
            if "operating margin" in lower:
                key = (target_period, "consolidated_adjusted")
                if key in seen_keys:
                    continue
                tokens = re.findall(r"-?\d+(?:\.\d+)?", row_text)
                if len(tokens) >= 3 and (val := parse_number(tokens[2])) is not None:
                    facts.append(
                        Fact(
                            company=company,
                            period=target_period,
                            period_type=section_kind,  # type: ignore[arg-type]
                            metric="operating_margin",
                            value=val,
                            unit="%",
                            basis="consolidated_adjusted",
                            source_file=source_file,
                            page=page_num,
                        )
                    )
                    seen_keys.add(key)
            elif lower.startswith("adjusted non-ifrs"):
                key = (target_period, "consolidated_adjusted")
                if key in seen_keys:
                    continue
                tokens = re.findall(r"-?[\d,]+(?:\.\d+)?", row_text)
                if len(tokens) >= 2 and (val := parse_number(tokens[1])) is not None:
                    facts.append(
                        Fact(
                            company=company,
                            period=target_period,
                            period_type=section_kind,  # type: ignore[arg-type]
                            metric="operating_margin",
                            value=val,
                            unit="%",
                            basis="consolidated_adjusted",
                            source_file=source_file,
                            page=page_num,
                        )
                    )
                    seen_keys.add(key)

    if (period, "consolidated") not in seen_keys:
        logger.warning("Could not extract quarterly operating_margin from %s", source_file)
    if fy_period and (fy_period, "consolidated") not in seen_keys:
        logger.warning("Could not extract full-year operating_margin from %s", source_file)

    return facts


def extract(pdf_path: str | Path, company: str = "infosys", period: str = "") -> list[Fact]:
    """Extract quarterly (and for Q4, full-year) facts from an Infosys Fact Sheet PDF."""
    path = Path(pdf_path)
    source_file = str(path.as_posix())
    facts: list[Fact] = []

    with pdfplumber.open(path) as pdf, pymupdf.open(path) as doc:
        facts.extend(_extract_page1_metrics(pdf, doc[0], company, period, source_file))
        if len(doc) >= 2:
            facts.extend(_extract_page2_metrics(doc[1], company, period, source_file))
        if len(doc) >= 3:
            facts.extend(_extract_pnl_margins(doc, company, period, source_file))

    return facts


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract facts from an Infosys Fact Sheet PDF.")
    parser.add_argument("pdf_path", type=Path, help="Path to fact_sheet.pdf.")
    parser.add_argument("--company", default="infosys")
    parser.add_argument("--period", required=True, help="Period identifier (e.g. FY26_Q1).")
    args = parser.parse_args()

    for fact in extract(args.pdf_path, company=args.company, period=args.period):
        print(
            f"{fact.company} {fact.period} {fact.metric} {fact.value} {fact.unit} "
            f"[{fact.basis}] (p.{fact.page})"
        )


if __name__ == "__main__":
    main()
