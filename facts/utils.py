"""Shared numeric parsing helpers for financial PDF extraction."""

from __future__ import annotations

import re

_NULL_TOKENS = {"", "-", "--", "---", "—", "–", "nil", "n/a", "na"}


def parse_number(raw: str | None) -> float | None:
    """Parse a financial number string into a float, or None if blank/dash/unparseable.

    Examples:
        '1,234.5' -> 1234.5
        '(3.2)'   -> -3.2
        '14.4%'   -> 14.4
        '--'      -> None
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if text.lower() in _NULL_TOKENS:
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()

    # Normalize PDF spacing artifacts around punctuation (e.g. "4 .8", "1 ,028")
    text = text.replace("%", "").replace("$", "").replace("₹", "").replace("Rs.", "").strip()
    text = re.sub(r"\s*\.\s*", ".", text)
    text = re.sub(r"\s*,\s*", ",", text)
    # Only rejoin split trailing decimals like "3,709.7 1", never merge distinct numbers.
    text = re.sub(r"(?<=\.\d)\s+(?=\d$)", "", text)
    if re.search(r"\s", text):
        return None
    text = text.replace(",", "")

    if text.lower() in _NULL_TOKENS:
        return None

    # Handle OCR artifact where thousands comma was read as a dot (e.g. "33.797.36")
    if text.count(".") > 1:
        parts = text.split(".")
        if all(p.isdigit() for p in parts) and all(len(p) == 3 for p in parts[1:-1]):
            text = "".join(parts[:-1]) + "." + parts[-1]
        else:
            return None

    try:
        value = float(text)
    except ValueError:
        return None

    return -value if negative else value
