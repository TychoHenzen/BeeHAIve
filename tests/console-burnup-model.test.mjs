import assert from "node:assert/strict";
import { test } from "node:test";
import { burnupSeries, dayLabel, niceTop, stacked } from "../beehaiive/web/console/burnup-model.js";

const REPOS = [
  { name: "o/a", opened: ["2026-01-01", "2026-01-03"], closed: ["2026-01-02"] },
  { name: "o/b", opened: ["2026-01-02"], closed: ["2026-01-03"] },
  { name: "o/unread", opened: null, closed: null },
];

test("totals run day by day from the first issue to today", () => {
  const data = burnupSeries(REPOS, "2026-01-04");
  assert.equal(dayLabel(data.first), "2026-01-01");
  assert.equal(data.length, 4);
  assert.deepEqual(data.series.map((one) => one.name), ["o/a", "o/b"]);
  assert.deepEqual(data.series[0].scope, [1, 1, 2, 2]);
  assert.deepEqual(data.series[0].done, [0, 1, 1, 1]);
});

test("the combined chart stacks each repository's done issues", () => {
  const data = burnupSeries(REPOS, "2026-01-04");
  const sum = stacked(data.series, data.length);
  assert.deepEqual(sum.scope, [1, 2, 3, 3]);
  assert.deepEqual(sum.done, [0, 1, 2, 2]);
  assert.deepEqual(sum.bands[1], { name: "o/b", bottom: [0, 1, 1, 1], top: [0, 1, 2, 2] });
});

test("no issues still gives a chart two days wide", () => {
  const data = burnupSeries([{ name: "o/a", opened: [], closed: [] }], "2026-01-04");
  assert.equal(data.length, 2);
  assert.deepEqual(data.series[0].scope, [0, 0]);
});

test("the axis top is a round number", () => {
  assert.equal(niceTop(0), 4);
  assert.equal(niceTop(1687), 2000);
});
