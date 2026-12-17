"""Strict 10-question hybrid search evaluation and baseline metrics."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from retrieval.search import SearchResult, search

BASELINE_PATH = Path("eval/results/baseline.json")


@dataclass(frozen=True)
class EvalQuestion:
    id: int
    company: str
    quarter: str
    category: str
    question: str
    expected_pages: tuple[int, ...]
    expected_speakers: tuple[str, ...]
    required_keywords: tuple[str, ...]


EVAL_QUESTIONS: list[EvalQuestion] = [
    EvalQuestion(
        id=1,
        company="infosys",
        quarter="FY26_Q1",
        category="Guidance (CFO remarks)",
        question="What is the operating margin guidance?",
        expected_pages=(7,),
        expected_speakers=("Jayesh Sanghrajka",),
        required_keywords=("20% to 22%", "operating margin guidance"),
    ),
    EvalQuestion(
        id=2,
        company="infosys",
        quarter="FY26_Q1",
        category="Causal / Margin decline",
        question="Why did management say margins would fall?",
        expected_pages=(5, 6),
        expected_speakers=("Jayesh Sanghrajka",),
        required_keywords=("headwinds", "compensation"),
    ),
    EvalQuestion(
        id=3,
        company="infosys",
        quarter="FY26_Q1",
        category="Paraphrased (dense semantic)",
        question="Will profitability stay steady?",
        expected_pages=(4, 5, 7, 16, 17, 18, 19),
        expected_speakers=("Jayesh Sanghrajka",),
        required_keywords=("operating margin",),
    ),
    EvalQuestion(
        id=4,
        company="infosys",
        quarter="FY26_Q1",
        category="Large deals & FCF (no figures)",
        question="What were the large deal signings and free cash flow?",
        expected_pages=(3, 4, 5),
        expected_speakers=("Salil Parekh", "Jayesh Sanghrajka"),
        required_keywords=("3.8 bn", "884 mn"),
    ),
    EvalQuestion(
        id=5,
        company="infosys",
        quarter="FY26_Q1",
        category="Revenue guidance & quarter filter check",
        question="What is the revised FY26 constant currency revenue guidance?",
        expected_pages=(3, 4, 7),
        expected_speakers=("Salil Parekh", "Jayesh Sanghrajka"),
        required_keywords=("1% to 3%", "guidance"),
    ),
    EvalQuestion(
        id=6,
        company="infosys",
        quarter="FY26_Q1",
        category="Headcount & attrition (no figures)",
        question="What were total headcount and attrition at quarter end?",
        expected_pages=(5, 6),
        expected_speakers=("Jayesh Sanghrajka",),
        required_keywords=("323,788", "attrition"),
    ),
    EvalQuestion(
        id=7,
        company="infosys",
        quarter="FY26_Q1",
        category="Q&A topic (Wage hike)",
        question="How is the wage hike phased out across the year?",
        expected_pages=(16, 17),
        expected_speakers=("Jayesh Sanghrajka",),
        required_keywords=("wage hike", "phased"),
    ),
    EvalQuestion(
        id=8,
        company="asian_paints",
        quarter="FY26_Q1",
        category="Decor volume growth (no figures)",
        question="How much did decorative paint volumes grow in India?",
        expected_pages=(3,),
        expected_speakers=("Amit Syngle",),
        required_keywords=("3.9%", "volume growth"),
    ),
    EvalQuestion(
        id=9,
        company="asian_paints",
        quarter="FY26_Q1",
        category="Cost impact (Anti-dumping duty)",
        question="What is the impact of anti-dumping duty on TiO2 raw material cost?",
        expected_pages=(23,),
        expected_speakers=("Amit Syngle",),
        required_keywords=("anti-dumping", "1.5% to 2.5%"),
    ),
    EvalQuestion(
        id=10,
        company="asian_paints",
        quarter="FY26_Q1",
        category="Guidance (PBDIT margins)",
        question="Are they keeping the 18 to 20% margin guidance?",
        expected_pages=(24,),
        expected_speakers=("Amit Syngle",),
        required_keywords=("18 to 20%", "guidance"),
    ),
]


def _matches_expectation(hit: SearchResult, q: EvalQuestion) -> bool:
    pages_covered = set(range(hit.page_start, hit.page_end + 1))
    page_ok = bool(pages_covered & set(q.expected_pages))
    speaker_ok = not q.expected_speakers or hit.speaker in q.expected_speakers
    text_lower = hit.text.lower()
    kw_ok = all(kw.lower() in text_lower for kw in q.required_keywords)
    return page_ok and speaker_ok and kw_ok


def run_eval(output_path: Path = BASELINE_PATH) -> dict[str, object]:
    p1_hits = 0
    hit3_count = 0
    reciprocal_ranks: list[float] = []
    all_quarters_matched = True
    question_records: list[dict[str, object]] = []

    for q in EVAL_QUESTIONS:
        results = search(q.question, company=q.company, quarter=q.quarter, limit=5)
        quarter_ok = bool(results) and all(r.quarter == q.quarter for r in results)
        if not quarter_ok:
            all_quarters_matched = False

        print("=" * 90)
        print(f"Q{q.id:02d} [{q.company} {q.quarter}] ({q.category}): {q.question}")

        first_match_rank: int | None = None
        for rank, r in enumerate(results, start=1):
            is_match = _matches_expectation(r, q)
            if is_match and first_match_rank is None:
                first_match_rank = rank
            mark = "MATCH" if is_match else "     "
            pages = (
                f"p.{r.page_start}"
                if r.page_start == r.page_end
                else f"p.{r.page_start}-{r.page_end}"
            )
            print(
                f"  [{rank}] {mark} score={r.score:.4f} | {r.speaker_role:10s} | "
                f"{r.speaker:18s} | {pages:7s} | {r.text[:80]!r}"
            )

        if first_match_rank == 1:
            p1_hits += 1
        if first_match_rank is not None and first_match_rank <= 3:
            hit3_count += 1
        rr = 1.0 / first_match_rank if first_match_rank is not None else 0.0
        reciprocal_ranks.append(rr)

        status = f"HIT (rank {first_match_rank})" if first_match_rank and first_match_rank <= 3 else "MISS"
        print(f"  => {status} | quarter_filter_ok={quarter_ok}")

        question_records.append(
            {
                **asdict(q),
                "first_match_rank": first_match_rank,
                "hit_at_1": first_match_rank == 1,
                "hit_at_3": first_match_rank is not None and first_match_rank <= 3,
                "reciprocal_rank": round(rr, 4),
                "quarter_filter_ok": quarter_ok,
                "top_results": [
                    {
                        "id": r.id,
                        "score": round(r.score, 4),
                        "speaker": r.speaker,
                        "speaker_role": r.speaker_role,
                        "quarter": r.quarter,
                        "page_start": r.page_start,
                        "page_end": r.page_end,
                    }
                    for r in results[:3]
                ],
            }
        )

    # Verify cross-quarter filter isolation against an unindexed future quarter
    unindexed_results = search(
        "What is the operating margin guidance?", company="infosys", quarter="FY28_Q1"
    )
    unindexed_quarter_empty = len(unindexed_results) == 0

    n = len(EVAL_QUESTIONS)
    precision_at_1 = round(p1_hits / n, 4)
    mrr = round(sum(reciprocal_ranks) / n, 4)
    hit_at_3 = round(hit3_count / n, 4)

    summary = {
        "total_questions": n,
        "precision_at_1": precision_at_1,
        "mrr": mrr,
        "hit_at_3": hit_at_3,
        "all_quarters_matched": all_quarters_matched,
        "unindexed_quarter_empty": unindexed_quarter_empty,
        "questions": question_records,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("=" * 90)
    print(
        f"precision@1={precision_at_1:.4f} | MRR={mrr:.4f} | hit@3={hit_at_3:.4f} "
        f"| quarter_ok={all_quarters_matched} | q2_empty={unindexed_quarter_empty}"
    )
    print(f"Saved baseline results to {output_path}")
    return summary


if __name__ == "__main__":
    run_eval()
