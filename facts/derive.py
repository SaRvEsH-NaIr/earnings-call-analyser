"""Derived financial metric calculations with documented formulas."""

from __future__ import annotations

PBDIT_MARGIN_FORMULA = (
    "(profit_before_associates_and_exceptional + finance_cost + depreciation "
    "- other_income + exceptional) / revenue_ops * 100"
)
REVENUE_GROWTH_YOY_FORMULA = "(current_revenue - prior_year_revenue) / prior_year_revenue * 100"


def pbdit_margin(
    revenue_ops: float,
    pbt: float,
    finance_cost: float,
    depreciation: float,
    other_income: float,
    exceptional: float = 0.0,
) -> float:
    """Compute Consolidated PBDIT margin (%).

    Formula: (pbt + finance_cost + depreciation - other_income + exceptional) / revenue_ops * 100
    where ``pbt`` is Profit before share of profit in associates and exceptional items
    (so ``exceptional`` is 0.0 when starting from that line, or the exceptional loss if
    starting from post-exceptional PBT). Verified against Asian Paints Q1 FY26 earnings
    call (July 29, 2025, p.17-18): computed 18.18% matches management's stated 18.2%.
    """
    if revenue_ops <= 0:
        raise ValueError(f"revenue_ops must be positive, got {revenue_ops}")
    pbdit = pbt + finance_cost + depreciation - other_income + exceptional
    return round((pbdit / revenue_ops) * 100.0, 2)


def revenue_growth_yoy(current_revenue: float, prior_year_revenue: float) -> float:
    """Compute YoY revenue growth (%) = (current - prior_year) / prior_year * 100."""
    if prior_year_revenue <= 0:
        raise ValueError(f"prior_year_revenue must be positive, got {prior_year_revenue}")
    return round(((current_revenue - prior_year_revenue) / prior_year_revenue) * 100.0, 2)
