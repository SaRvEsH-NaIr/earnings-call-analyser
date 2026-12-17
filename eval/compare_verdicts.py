"""Compare saved checker verdicts with independently labelled guidance."""

import argparse
import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
from typing import get_args

from checker.verdict import Outcome
from claims.models import Claim, key, rows
from facts.schema import DB_PATH

GOLD = Path("eval/verdicts_gold.jsonl")
OUTPUT = Path("eval/verdict_baseline.json")
LABELS = get_args(Outcome)


def compare(gold: Iterable[dict], conn: sqlite3.Connection) -> dict:
    """Score all gold rows. Unmatched checker rows are counted separately."""
    cursor = conn.cursor()
    cursor.row_factory = sqlite3.Row
    pending = {}
    for record in cursor.execute("SELECT * FROM verdicts"):
        result = dict(record)
        pending[key(result)] = result

    confusion = {label: dict.fromkeys(LABELS, 0) for label in LABELS}
    mismatches = []
    missing = []
    correct = 0
    seen = set()
    for row in gold:
        identity = key(row)
        if identity in seen:
            raise ValueError(f"Duplicate gold claim {identity}")
        seen.add(identity)
        expected = row.get("expected_verdict", row.get("verdict"))
        if expected not in LABELS:
            raise ValueError(f"Invalid expected verdict {expected!r} for {identity}")
        result = pending.pop(identity, None)
        if result is None:
            missing.append(row)
            continue
        actual = result["verdict"]
        confusion[expected][actual] += 1
        correct += expected == actual
        if expected != actual or row["actual_value"] != result["actual_value"]:
            mismatches.append(
                {
                    "chunk_id": row["chunk_id"],
                    "quote": row["quote"],
                    "claim": {
                        f: result[f]
                        for f in Claim.model_fields
                        if f != "quote" and f in result
                    },
                    "expected_verdict": expected,
                    "checker_verdict": actual,
                    "expected_actual_value": row["actual_value"],
                    "checker_actual_value": result["actual_value"],
                    "reason": result["reason"],
                    "note": row.get("note", row.get("reason")),
                }
            )
    return {
        "total_gold": len(seen),
        "matched": len(seen) - len(missing),
        "correct": correct,
        "accuracy": correct / len(seen) if seen else 0.0,
        "confusion": confusion,
        "mismatches": mismatches,
        "missing_count": len(missing),
        "extra_count": len(pending),
        "missing": missing,
        "extra": list(pending.values()),
    }


def print_report(report: dict) -> None:
    for item in report["mismatches"]:
        print(f"\n{item['chunk_id']}  {item['quote']}")
        print(" ".join(f"{k}={v}" for k, v in item["claim"].items()))
        print(
            f"Expected {item['expected_verdict']} (actual_value={item['expected_actual_value']})"
        )
        print(
            f"Checker  {item['checker_verdict']} (actual_value={item['checker_actual_value']})"
        )
        print("Checker reason:", item["reason"])
        if item["note"]:
            print("Gold note:", item["note"])
    print(
        f"\nVerdict accuracy: {report['accuracy']:.2%} ({report['correct']}/{report['total_gold']})"
    )
    print("Matched claims: expected rows, checker columns")
    print(f"{'Expected':<13}" + "".join(f"{v:>13}" for v in LABELS))
    for expected, counts in report["confusion"].items():
        print(f"{expected:<13}" + "".join(f"{counts[v]:>13}" for v in LABELS))
    print("Gold rows without checker result:", report["missing_count"])
    print("Checker results without gold row:", report["extra_count"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--min-accuracy", type=float, default=0.0, help="Minimum fraction from 0 to 1"
    )
    args = parser.parse_args(argv)
    if not 0 <= args.min_accuracy <= 1:
        parser.error("--min-accuracy must be between 0 and 1")
    with closing(
        sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        report = compare(rows(GOLD), conn)
    print_report(report)
    OUTPUT.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return int(report["accuracy"] < args.min_accuracy)


if __name__ == "__main__":
    raise SystemExit(main())
