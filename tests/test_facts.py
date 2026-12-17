"""Unit and PDF verification tests for financial facts extraction."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from facts.derive import pbdit_margin, revenue_growth_yoy
from facts.extract_asian_paints import extract as extract_asian_paints
from facts.extract_infosys import extract as extract_infosys
from facts.load import upsert_facts
from facts.schema import Fact, map_label_to_metric
from facts.utils import parse_number

INFOSYS_Q1_PDF = Path("data/infosys/FY26_Q1/fact_sheet.pdf")
INFOSYS_Q2_PDF = Path("data/infosys/FY26_Q2/fact_sheet.pdf")
INFOSYS_Q3_PDF = Path("data/infosys/FY26_Q3/fact_sheet.pdf")
INFOSYS_Q4_PDF = Path("data/infosys/FY26_Q4/fact_sheet.pdf")
INFOSYS_FY27_Q1_PDF = Path("data/infosys/FY27_Q1/fact_sheet.pdf")
INFOSYS_FY27_Q2_PDF = Path("data/infosys/FY27_Q2/fact_sheet.pdf")
ASIAN_PAINTS_Q1_PDF = Path("data/asian_paints/FY26_Q1/results.pdf")
ASIAN_PAINTS_Q2_PDF = Path("data/asian_paints/FY26_Q2/results.pdf")
ASIAN_PAINTS_Q3_PDF = Path("data/asian_paints/FY26_Q3/results.pdf")
ASIAN_PAINTS_Q4_PDF = Path("data/asian_paints/FY26_Q4/results.pdf")
ASIAN_PAINTS_FY27_Q1_PDF = Path("data/asian_paints/FY27_Q1/results.pdf")
ASIAN_PAINTS_FY27_Q2_PDF = Path("data/asian_paints/FY27_Q2/results.pdf")

EXPECTED: dict[tuple[str, str, str, str], float] = {
    # FY26 Q1
    ("infosys", "FY26_Q1", "revenue_growth_cc_yoy", "consolidated_cc"): 3.8,
    ("infosys", "FY26_Q1", "operating_margin", "consolidated"): 20.8,
    ("infosys", "FY26_Q1", "attrition_ltm", "consolidated"): 14.4,
    ("infosys", "FY26_Q1", "free_cash_flow", "consolidated"): 884.0,
    ("asian_paints", "FY26_Q1", "revenue_growth_yoy", "consolidated"): -0.35,
    ("asian_paints", "FY26_Q1", "pbdit_margin", "consolidated"): 18.18,
    # FY26 Q2
    ("infosys", "FY26_Q2", "revenue_growth_cc_yoy", "consolidated_cc"): 2.9,
    ("infosys", "FY26_Q2", "operating_margin", "consolidated"): 21.0,
    ("infosys", "FY26_Q2", "attrition_ltm", "consolidated"): 14.3,
    ("infosys", "FY26_Q2", "free_cash_flow", "consolidated"): 1101.0,
    ("asian_paints", "FY26_Q2", "revenue_growth_yoy", "consolidated"): 6.28,
    ("asian_paints", "FY26_Q2", "pbdit_margin", "consolidated"): 17.62,
    # FY26 Q3
    ("infosys", "FY26_Q3", "revenue_growth_cc_yoy", "consolidated_cc"): 1.7,
    ("infosys", "FY26_Q3", "operating_margin", "consolidated"): 18.4,
    ("infosys", "FY26_Q3", "operating_margin", "consolidated_adjusted"): 21.2,
    ("infosys", "FY26_Q3", "attrition_ltm", "consolidated"): 12.3,
    ("infosys", "FY26_Q3", "free_cash_flow", "consolidated"): 915.0,
    ("asian_paints", "FY26_Q3", "revenue_growth_yoy", "consolidated"): 3.71,
    ("asian_paints", "FY26_Q3", "pbdit_margin", "consolidated"): 20.09,
    # FY26 Q4 (quarter + full_year FY26)
    ("infosys", "FY26_Q4", "revenue_growth_cc_yoy", "consolidated_cc"): 4.1,
    ("infosys", "FY26_Q4", "operating_margin", "consolidated"): 20.9,
    ("infosys", "FY26_Q4", "attrition_ltm", "consolidated"): 12.6,
    ("infosys", "FY26_Q4", "free_cash_flow", "consolidated"): 833.0,
    ("infosys", "FY26", "revenue_growth_cc_yoy", "consolidated_cc"): 3.1,
    ("infosys", "FY26", "operating_margin", "consolidated"): 20.3,
    ("infosys", "FY26", "operating_margin", "consolidated_adjusted"): 21.0,
    ("infosys", "FY26", "free_cash_flow", "consolidated"): 3700.0,
    ("asian_paints", "FY26_Q4", "revenue_growth_yoy", "consolidated"): 10.62,
    ("asian_paints", "FY26_Q4", "pbdit_margin", "consolidated"): 19.32,
    ("asian_paints", "FY26", "revenue_growth_yoy", "consolidated"): 4.95,
    ("asian_paints", "FY26", "pbdit_margin", "consolidated"): 18.82,
    # FY27 Q1
    ("infosys", "FY27_Q1", "revenue_growth_cc_yoy", "consolidated_cc"): 2.4,
    ("infosys", "FY27_Q1", "operating_margin", "consolidated"): 21.1,
    ("infosys", "FY27_Q1", "attrition_ltm", "consolidated"): 13.0,
    ("infosys", "FY27_Q1", "free_cash_flow", "consolidated"): 955.0,
    ("asian_paints", "FY27_Q1", "revenue_growth_yoy", "consolidated"): 17.94,
    ("asian_paints", "FY27_Q1", "pbdit_margin", "consolidated"): 20.57,
    # FY27 Q2
    ("infosys", "FY27_Q2", "revenue_growth_cc_yoy", "consolidated_cc"): 1.5,
    ("infosys", "FY27_Q2", "operating_margin", "consolidated"): 21.0,
    ("infosys", "FY27_Q2", "attrition_ltm", "consolidated"): 12.7,
    ("infosys", "FY27_Q2", "free_cash_flow", "consolidated"): 928.0,
    ("asian_paints", "FY27_Q2", "revenue_growth_yoy", "consolidated"): 16.94,
    ("asian_paints", "FY27_Q2", "pbdit_margin", "consolidated"): 15.61,
}


def test_parse_number_examples():
    assert parse_number("1,234.5") == 1234.5
    assert parse_number("(3.2)") == -3.2
    assert parse_number("14.4%") == 14.4
    assert parse_number("--") is None
    assert parse_number("-") is None
    assert parse_number("") is None
    assert parse_number("$884") == 884.0
    assert parse_number("4 .8") == 4.8
    assert parse_number("33.797.36") == 33797.36
    assert parse_number("4003.55 918.21") is None


def test_unknown_metric_and_label_rejected():
    assert map_label_to_metric("Unknown Accounting Row") is None
    with pytest.raises(ValidationError):
        Fact(
            company="infosys",
            period="FY26_Q1",
            metric="nonexistent_metric",
            value=10.0,
            unit="%",
            basis="consolidated",
            source_file="fact_sheet.pdf",
            page=1,
        )
    with pytest.raises(ValidationError):
        Fact(
            company="infosys",
            period="FY26_Q1",
            metric="operating_margin",
            value=20.8,
            unit="USD_mn",
            basis="consolidated",
            source_file="fact_sheet.pdf",
            page=3,
        )


def test_plausibility_ranges_reject_outliers():
    with pytest.raises(ValidationError):
        Fact(
            company="infosys",
            period="FY26_Q3",
            metric="operating_margin",
            value=85.0,
            unit="%",
            basis="consolidated",
            source_file="fact_sheet.pdf",
            page=3,
        )
    with pytest.raises(ValidationError):
        Fact(
            company="asian_paints",
            period="FY26_Q1",
            metric="pbdit_margin",
            value=2.0,
            unit="%",
            basis="consolidated",
            source_file="results.pdf",
            page=9,
        )


def test_derived_formulas_match_calculator():
    assert (
        pbdit_margin(
            revenue_ops=8938.55,
            pbt=1472.39,
            finance_cost=44.50,
            depreciation=300.87,
            other_income=192.79,
            exceptional=0.0,
        )
        == 18.18
    )
    assert revenue_growth_yoy(8938.55, 8969.73) == -0.35


def test_upsert_facts_is_idempotent(tmp_path: Path):
    db_file = tmp_path / "facts.sqlite"
    sample = [
        Fact(
            company="infosys",
            period="FY26_Q1",
            metric="operating_margin",
            value=20.8,
            unit="%",
            basis="consolidated",
            source_file="fact_sheet.pdf",
            page=3,
        )
    ]
    assert upsert_facts(sample, db_path=db_file) == 1
    assert upsert_facts(sample, db_path=db_file) == 1


def _assert_expected_for_pdf(extractor, pdf_path: Path, company: str, file_period: str, target_periods: set[str]):
    facts = {(f.period, f.metric, f.basis): f.value for f in extractor(pdf_path, company, file_period)}
    for (exp_company, exp_period, metric, basis), expected_val in EXPECTED.items():
        if exp_company == company and exp_period in target_periods:
            assert facts[(exp_period, metric, basis)] == expected_val


@pytest.mark.skipif(not INFOSYS_Q1_PDF.exists(), reason="PDF not available")
def test_infosys_fy26_q1_expected_facts():
    _assert_expected_for_pdf(extract_infosys, INFOSYS_Q1_PDF, "infosys", "FY26_Q1", {"FY26_Q1"})


@pytest.mark.skipif(not INFOSYS_Q2_PDF.exists(), reason="PDF not available")
def test_infosys_fy26_q2_expected_facts():
    _assert_expected_for_pdf(extract_infosys, INFOSYS_Q2_PDF, "infosys", "FY26_Q2", {"FY26_Q2"})


@pytest.mark.skipif(not INFOSYS_Q3_PDF.exists(), reason="PDF not available")
def test_infosys_fy26_q3_expected_facts():
    _assert_expected_for_pdf(extract_infosys, INFOSYS_Q3_PDF, "infosys", "FY26_Q3", {"FY26_Q3"})


@pytest.mark.skipif(not INFOSYS_Q4_PDF.exists(), reason="PDF not available")
def test_infosys_fy26_q4_and_full_year_expected_facts():
    _assert_expected_for_pdf(
        extract_infosys, INFOSYS_Q4_PDF, "infosys", "FY26_Q4", {"FY26_Q4", "FY26"}
    )


@pytest.mark.skipif(not INFOSYS_FY27_Q1_PDF.exists(), reason="PDF not available")
def test_infosys_fy27_q1_expected_facts():
    _assert_expected_for_pdf(
        extract_infosys, INFOSYS_FY27_Q1_PDF, "infosys", "FY27_Q1", {"FY27_Q1"}
    )


@pytest.mark.skipif(not INFOSYS_FY27_Q2_PDF.exists(), reason="PDF not available")
def test_infosys_fy27_q2_expected_facts():
    _assert_expected_for_pdf(
        extract_infosys, INFOSYS_FY27_Q2_PDF, "infosys", "FY27_Q2", {"FY27_Q2"}
    )


@pytest.mark.skipif(not ASIAN_PAINTS_Q1_PDF.exists(), reason="PDF not available")
def test_asian_paints_fy26_q1_expected_facts():
    _assert_expected_for_pdf(
        extract_asian_paints, ASIAN_PAINTS_Q1_PDF, "asian_paints", "FY26_Q1", {"FY26_Q1"}
    )


@pytest.mark.skipif(not ASIAN_PAINTS_Q2_PDF.exists(), reason="PDF not available")
def test_asian_paints_fy26_q2_expected_facts():
    _assert_expected_for_pdf(
        extract_asian_paints, ASIAN_PAINTS_Q2_PDF, "asian_paints", "FY26_Q2", {"FY26_Q2"}
    )


@pytest.mark.skipif(not ASIAN_PAINTS_Q3_PDF.exists(), reason="PDF not available")
def test_asian_paints_fy26_q3_expected_facts():
    _assert_expected_for_pdf(
        extract_asian_paints, ASIAN_PAINTS_Q3_PDF, "asian_paints", "FY26_Q3", {"FY26_Q3"}
    )


@pytest.mark.skipif(not ASIAN_PAINTS_Q4_PDF.exists(), reason="PDF not available")
def test_asian_paints_fy26_q4_and_full_year_expected_facts():
    _assert_expected_for_pdf(
        extract_asian_paints, ASIAN_PAINTS_Q4_PDF, "asian_paints", "FY26_Q4", {"FY26_Q4", "FY26"}
    )


@pytest.mark.skipif(not ASIAN_PAINTS_FY27_Q1_PDF.exists(), reason="PDF not available")
def test_asian_paints_fy27_q1_expected_facts():
    _assert_expected_for_pdf(
        extract_asian_paints, ASIAN_PAINTS_FY27_Q1_PDF, "asian_paints", "FY27_Q1", {"FY27_Q1"}
    )


@pytest.mark.skipif(not ASIAN_PAINTS_FY27_Q2_PDF.exists(), reason="PDF not available")
def test_asian_paints_fy27_q2_expected_facts():
    _assert_expected_for_pdf(
        extract_asian_paints, ASIAN_PAINTS_FY27_Q2_PDF, "asian_paints", "FY27_Q2", {"FY27_Q2"}
    )
