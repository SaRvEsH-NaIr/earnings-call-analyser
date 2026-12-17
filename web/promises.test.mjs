import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

const vite = await createServer({
  server: { middlewareMode: true, hmr: false },
  appType: "custom",
});
const { groupPromises } = await vite.ssrLoadModule("/src/promises.ts");
await vite.close();

const first = {
  company: "infosys",
  call_quarter: "FY26_Q1",
  period: "FY26",
  period_type: "full_year",
  metric: "operating_margin",
  comparison: "range",
  low: 20,
  high: 22,
  unit: "%",
  basis: "unspecified",
  actual_value: 20.3,
  verdict: "Met",
  speaker: "CEO",
  page: 3,
  quote: "Margin guidance is unchanged.",
  reviewed: true,
  id: 1,
};
const second = {
  ...first,
  id: 2,
  speaker: "CFO",
  page: 7,
  quote: "We expect 20% to 22%.",
};

test("counts a repeated promise once and retains distinct evidence", () => {
  const { cards, summary } = groupPromises([first, second, second]);
  assert.equal(summary.total, 1);
  assert.equal(summary.Met, 1);
  assert.deepEqual(cards[0].mentions, [second]);
  assert.equal(cards[0].speaker, "CEO");
  assert.equal(
    groupPromises([{ ...first, reviewed: false }, second]).cards[0].speaker,
    "CFO",
  );
});

test("separates different targets, timeframes, bases and outcomes", () => {
  for (const diff of [
    { low: 21 },
    { high: 23 },
    { period: null },
    { period: "FY27" },
    { company: "asian_paints" },
    { call_quarter: "FY26_Q2" },
    { metric: "pbdit_margin" },
    { basis: "consolidated_adjusted" },
    { verdict: "Pending" },
    { comparison: "at_least" },
  ]) {
    assert.equal(
      groupPromises([first, { ...second, ...diff }]).summary.total,
      2,
    );
  }
});
