import type { Card, Summary } from "./api";

export type PromiseCard = Card & { mentions: Card[] };

// Keep the underlying quote-level records intact for review and evaluation.
export function groupPromises(rows: Card[]) {
  const groups = new Map<string, PromiseCard>();
  const summary: Summary = {
    total: 0,
    Met: 0,
    Exceeded: 0,
    Missed: 0,
    Pending: 0,
    Cant_verify: 0,
  };
  for (const row of rows) {
    // Avoid merging unrelated qualitative statements or conflicting outcomes.
    const key = JSON.stringify([
      row.company,
      row.call_quarter,
      row.metric,
      row.unit,
      row.basis,
      row.period,
      row.period_type,
      row.comparison,
      row.low,
      row.high,
      row.verdict,
      row.actual_value,
      row.comparison === "none" ? row.quote : null,
    ]);
    const current = groups.get(key);
    if (!current) {
      groups.set(key, { ...row, mentions: [] });
      summary.total++;
      summary[row.verdict]++;
      continue;
    }
    if (
      [current, ...current.mentions].some(
        (m) =>
          m.speaker === row.speaker &&
          m.page === row.page &&
          m.quote === row.quote,
      )
    )
      continue;
    if (row.reviewed && !current.reviewed) {
      const { mentions, ...previous } = current;
      groups.set(key, { ...row, mentions: [previous, ...mentions] });
    } else {
      current.mentions.push(row);
    }
  }
  return { summary, cards: Array.from(groups.values()) };
}
