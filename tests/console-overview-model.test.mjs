import assert from "node:assert/strict";
import { test } from "node:test";

import {
  costOf,
  DAY_MS,
  failureCauses,
  hourTicks,
  lanes,
  markSpan,
  MOST_ROWS,
  overviewEntries,
  overviewKind,
  reachedStart,
  spendBy,
  spendTotal,
  tally,
  windowRuns,
} from "../beehaiive/web/console/overview-model.js";

const NOW = Date.parse("2026-12-04T12:00:00Z");
const HOUR = 60 * 60 * 1000;
const at = (hoursAgo) => new Date(NOW - hoursAgo * HOUR).toISOString();

const run = (
  id,
  { hoursAgo = 1, ranMinutes = 5, status = "completed", project = "o/a", workflow = "pbi-merge-queue", cost } = {},
) => ({
  id,
  status,
  codebase_name: project,
  workflow_name: workflow,
  started_at: at(hoursAgo),
  completed_at: status === "running" || status === "paused" ? null : at(hoursAgo - ranMinutes / 60),
  metadata: cost === undefined ? {} : { total_cost_usd: cost },
});

// Each outcome as BeeHAIve reads it: under the status its run has now, unless
// a test names another.
const entriesOf = (runs, outcomes = {}) => {
  const status = (id) => runs.find((r) => r.id === id)?.status;
  const read = Object.fromEntries(
    Object.entries(outcomes).map(([id, outcome]) => [id, { status: status(id), ...outcome }]),
  );
  return overviewEntries(runs, read, NOW);
};

test("paging stops at the first page that reaches back past the window", () => {
  const from = NOW - DAY_MS;
  assert.equal(reachedStart([run("a", { hoursAgo: 2 }), run("b", { hoursAgo: 23 })], from), false);
  assert.equal(reachedStart([run("a", { hoursAgo: 23 }), run("b", { hoursAgo: 25 })], from), true);
  assert.equal(reachedStart([], from), true);
  assert.equal(reachedStart(null, from), true);
  // A run with no start time cannot say how old the page is.
  assert.equal(reachedStart([{ id: "x", started_at: null }], from), false);
});

test("the window keeps runs started in the last day, each once, newest first", () => {
  const older = run("old", { hoursAgo: 25 });
  const kept = windowRuns(
    [run("b", { hoursAgo: 3 }), run("a", { hoursAgo: 1 }), older, run("b", { hoursAgo: 3 }), { id: "x" }],
    NOW,
  );
  assert.deepEqual(
    kept.map((r) => r.id),
    ["a", "b"],
  );
  // Archon writes some times with a space and no zone; those are UTC.
  const spaced = { id: "s", started_at: "2026-12-04 11:00:00" };
  assert.deepEqual(
    windowRuns([spaced], NOW).map((r) => r.id),
    ["s"],
  );
});

test("a finished run counts as what it did, a live one by its status", () => {
  for (const kind of ["worked", "scripted", "idle", "failed", "cancelled", "unclear"]) {
    assert.equal(overviewKind(run("a"), { kind }), kind);
  }
  assert.equal(overviewKind(run("a", { status: "running" }), { kind: "active" }), "running");
  assert.equal(overviewKind(run("a", { status: "pending" }), null), "running");
  assert.equal(overviewKind(run("a", { status: "paused" }), { kind: "active" }), "paused");
  // Finished by Archon's account, but not read yet: never guessed as idle or worked.
  assert.equal(overviewKind(run("a"), null), "unread");
  assert.equal(overviewKind(run("a"), { kind: "active" }), "unread");
});

test("a run with no cost recorded is not a run that cost nothing", () => {
  assert.equal(costOf(run("a", { cost: 1.25 })), 1.25);
  assert.equal(costOf(run("a", { cost: 0 })), 0);
  assert.equal(costOf(run("a")), null);
  assert.equal(costOf(run("a", { cost: "3" })), null);
  assert.equal(costOf({ id: "a", metadata: null }), null);
  const total = spendTotal(entriesOf([run("a", { cost: 2 }), run("b"), run("c", { cost: 0.5 })]));
  assert.deepEqual(total, { cost: 2.5, priced: 2, runs: 3 });
});

test("an entry runs from its start to its end, and a live run to now", () => {
  const [done, live, endless] = entriesOf([
    run("done", { hoursAgo: 2, ranMinutes: 30 }),
    run("live", { hoursAgo: 1, status: "running" }),
    { id: "endless", status: "completed", started_at: at(3), completed_at: null },
  ]);
  assert.equal(done.end - done.start, 30 * 60 * 1000);
  assert.equal(live.end, NOW);
  assert.equal(endless.end, endless.start);
  const [bare] = entriesOf([{ id: "bare", status: "completed" }]);
  assert.equal(bare.project, "No project");
  assert.equal(bare.workflow, "unknown");
});

test("the tally counts every kind and the total", () => {
  const entries = entriesOf([run("a"), run("b"), run("c"), run("d", { status: "running" })], {
    a: { kind: "worked" },
    b: { kind: "idle" },
    c: { kind: "scripted" },
  });
  const { total, counts } = tally(entries);
  assert.equal(total, 4);
  assert.equal(counts.worked, 1);
  assert.equal(counts.idle, 1);
  assert.equal(counts.scripted, 1);
  assert.equal(counts.unread, 0);
  assert.equal(counts.running, 1);
  assert.equal(counts.failed, 0);
});

test("an outcome read while the run had another status counts as not read yet", () => {
  // The run failed, then the owner abandoned it, which cancelled it.
  const [abandoned] = entriesOf(
    [run("a", { status: "cancelled" })],
    { a: { kind: "failed", status: "failed", headline: "Timed out" } },
  );
  assert.equal(abandoned.kind, "unread");
  assert.equal(abandoned.outcome, null);
  assert.deepEqual(failureCauses([abandoned]), { transient: [], real: [] });
});

test("spend groups by project or workflow, most first", () => {
  const entries = entriesOf([
    run("a", { project: "o/a", workflow: "build", cost: 1 }),
    run("b", { project: "o/b", workflow: "build", cost: 4 }),
    run("c", { project: "o/a", workflow: "refine", cost: 2 }),
    run("d", { project: "o/c", workflow: "refine" }),
    run("e", { project: "o/d", workflow: "ask" }),
    run("f", { project: "o/d", workflow: "ask" }),
  ]);
  assert.deepEqual(spendBy(entries, "project"), [
    { name: "o/b", cost: 4, priced: 1, runs: 1 },
    { name: "o/a", cost: 3, priced: 2, runs: 2 },
    { name: "o/d", cost: 0, priced: 0, runs: 2 },
    { name: "o/c", cost: 0, priced: 0, runs: 1 },
  ]);
  assert.deepEqual(
    spendBy(entries, "workflow").map((group) => [group.name, group.cost]),
    [
      ["build", 5],
      ["refine", 2],
      ["ask", 0],
    ],
  );
});

test("failure causes group by sentence and split retries from real failures", () => {
  const github = { kind: "failed", headline: "GitHub could not be reached", transient: true };
  const entries = entriesOf(
    [
      run("a", { hoursAgo: 5, workflow: "pbi-merge-queue" }),
      run("b", { hoursAgo: 2, workflow: "pbi-refine-queue" }),
      run("c", { hoursAgo: 3, workflow: "pbi-merge-queue" }),
      run("d"),
      run("e"),
      run("f"),
    ],
    {
      a: github,
      b: github,
      c: github,
      d: { kind: "failed", headline: "pbi.mjs: the Project has no Status field", transient: false },
      e: { kind: "failed", headline: "", transient: false },
      f: { kind: "cancelled", headline: "Cancelled by the owner", transient: false },
    },
  );
  const { transient, real } = failureCauses(entries);
  assert.equal(transient.length, 1);
  assert.equal(transient[0].text, "GitHub could not be reached");
  assert.equal(transient[0].count, 3);
  assert.equal(transient[0].workflows, "pbi-merge-queue 2, pbi-refine-queue 1");
  assert.deepEqual(
    transient[0].runs.map((r) => r.id),
    ["b", "c", "a"],
  );
  // A cancelled run did not fail on its own, so it names no cause here.
  assert.deepEqual(
    real.map((cause) => [cause.text, cause.count]),
    [
      ["No cause recorded", 1],
      ["pbi.mjs: the Project has no Status field", 1],
    ],
  );
  assert.deepEqual(failureCauses([]), { transient: [], real: [] });
});

test("a lane puts idle runs on its floor and stacks runs whose marks would touch", () => {
  const runs = [
    run("w1", { hoursAgo: 10, ranMinutes: 600 }),
    run("w2", { hoursAgo: 10 - 10 / 60, ranMinutes: 30 }),
    run("w3", { hoursAgo: 9, ranMinutes: 10 }),
    run("i1", { hoursAgo: 9 }),
    run("z", { project: null, hoursAgo: 1 }),
    run("b", { project: "o/b", hoursAgo: 24 }),
  ];
  const outcomes = {
    w1: { kind: "worked" },
    w2: { kind: "failed" },
    w3: { kind: "worked" },
    i1: { kind: "idle" },
    z: { kind: "worked" },
    b: { kind: "worked" },
  };
  const drawn = lanes(entriesOf(runs, outcomes), NOW);
  assert.deepEqual(
    drawn.map((lane) => lane.name),
    ["o/a", "o/b", "No project"],
  );
  const [a, b] = drawn;
  assert.deepEqual(
    a.idle.map((mark) => mark.entry.run.id),
    ["i1"],
  );
  // w2 starts 10 minutes after w1, inside the 20 minutes one mark covers, so
  // it takes a second row. w3 starts an hour later and goes back to the
  // first, although w1 ran for ten hours: a mark is a moment, not a duration.
  assert.deepEqual(
    a.rows.map((row) => row.map((mark) => mark.entry.run.id)),
    [["w1", "w3"], ["w2"]],
  );
  assert.equal(a.counts.worked, 2);
  assert.equal(a.counts.failed, 1);
  assert.equal(a.counts.idle, 1);
  const [w1] = a.rows[0];
  assert.ok(Math.abs(w1.x - 14 / 24) < 1e-9);
  // A run that started as the window opened sits at its left edge.
  assert.equal(b.rows[0][0].x, 0);
  // A wider mark covers more time, so w3 no longer fits beside w1.
  const [wide] = lanes(entriesOf(runs, outcomes), NOW, { markMs: 2 * HOUR });
  assert.deepEqual(
    wide.rows.map((row) => row.map((mark) => mark.entry.run.id)),
    [["w1"], ["w2"], ["w3"]],
  );
});

test("a lane stops adding rows and shares the one that frees first", () => {
  const runs = Array.from({ length: MOST_ROWS + 2 }, (_, i) => run(`r${i}`, { hoursAgo: 10 - i / 60 }));
  const outcomes = Object.fromEntries(runs.map((r) => [r.id, { kind: "worked" }]));
  const [lane] = lanes(entriesOf(runs, outcomes), NOW);
  assert.equal(lane.rows.length, MOST_ROWS);
  assert.deepEqual(
    lane.rows[0].map((mark) => mark.entry.run.id),
    ["r0", `r${MOST_ROWS}`],
  );
  assert.deepEqual(
    lane.rows[1].map((mark) => mark.entry.run.id),
    ["r1", `r${MOST_ROWS + 1}`],
  );
});

test("a mark covers the time its width spans on the track", () => {
  // On an 868px track, a 10px mark's left edge moves 858px across the day.
  assert.equal(markSpan(868, 10), (DAY_MS * 10) / 858);
  // A track that is not laid out yet gets 20 minutes.
  assert.equal(markSpan(0, 10), DAY_MS / 72);
  assert.equal(markSpan(15, 10), DAY_MS / 72);
});

test("hour ticks fall on local hours that divide by six, inside the window", () => {
  const ticks = hourTicks(NOW);
  assert.ok(ticks.length >= 3 && ticks.length <= 4);
  for (const tick of ticks) {
    assert.ok(tick.x > 0 && tick.x <= 1);
    const when = new Date(NOW - DAY_MS + tick.x * DAY_MS);
    assert.equal(when.getMinutes(), 0);
    assert.equal(when.getHours() % 6, 0);
    assert.equal(tick.label, `${String(when.getHours()).padStart(2, "0")}:00`);
  }
  assert.deepEqual(
    ticks.map((tick) => tick.x),
    [...ticks.map((tick) => tick.x)].sort((p, q) => p - q),
  );
  assert.equal(hourTicks(NOW, { everyHours: 1 }).length, 24);
});
