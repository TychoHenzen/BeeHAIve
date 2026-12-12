import assert from "node:assert/strict";
import { test } from "node:test";

import { MOST_PAGES, PAGE_SIZE } from "../beehaiive/web/console/overview-model.js";
import { readDay, readOutcomes, throttled } from "../beehaiive/web/console/overview-reader.js";

const NOW = Date.parse("2026-12-04T12:00:00Z");
const HOUR = 60 * 60 * 1000;
const started = (id, hoursAgo) => ({ id, started_at: new Date(NOW - hoursAgo * HOUR).toISOString() });
const ids = (runs) => runs.map((run) => run.id);
// Lets a read that already resolved finish its own bookkeeping.
const settle = () => new Promise((resolve) => setImmediate(resolve));

// A dashboard that serves `pages` in order and records what each request asked.
function dashboard(pages) {
  const asked = [];
  return {
    asked,
    async runs(query) {
      asked.push(query);
      return { runs: pages[asked.length - 1] ?? [] };
    },
  };
}

test("the day is read page by page until a page reaches back past it", async () => {
  const api = dashboard([[started("a", 1), started("b", 2)], [started("c", 20), started("d", 25)], [started("e", 30)]]);
  const day = await readDay(api, NOW);
  assert.deepEqual(ids(day.runs), ["a", "b", "c", "d"]);
  assert.equal(day.complete, true);
  assert.deepEqual(api.asked, [
    { limit: PAGE_SIZE, offset: 0 },
    { limit: PAGE_SIZE, offset: 2 },
  ]);
});

test("a dashboard with no runs is a complete, empty day", async () => {
  assert.deepEqual(await readDay(dashboard([]), NOW), { runs: [], complete: true });
  assert.deepEqual(await readDay({ runs: async () => null }, NOW), { runs: [], complete: true });
});

test("a day busier than the pages allow says it is incomplete", async () => {
  const api = dashboard(Array.from({ length: MOST_PAGES + 1 }, (_, page) => [started(`r${page}`, 1)]));
  const day = await readDay(api, NOW);
  assert.equal(day.complete, false);
  assert.equal(api.asked.length, MOST_PAGES);
  assert.equal(day.runs.length, MOST_PAGES);
});

test("outcomes are read in batches the endpoint accepts, and drawn after each", async () => {
  const sizes = [];
  const api = {
    async outcomes(batch) {
      sizes.push(batch.length);
      return { outcomes: Object.fromEntries(batch.map((id) => [id, { kind: "idle" }])) };
    },
  };
  const outcomes = { earlier: { kind: "worked" } };
  let draws = 0;
  const wanted = Array.from({ length: 450 }, (_, i) => `id${i}`);
  await readOutcomes(api, wanted, outcomes, { onBatch: () => (draws += 1) });
  assert.deepEqual(sizes, [200, 200, 50]);
  assert.equal(draws, 3);
  assert.equal(Object.keys(outcomes).length, 451);
  assert.deepEqual(outcomes.earlier, { kind: "worked" });
  // A reply with no outcomes adds nothing, and nothing to read asks nothing.
  await readOutcomes({ outcomes: async () => null }, ["x"], outcomes);
  assert.equal(outcomes.x, undefined);
  await readOutcomes({ outcomes: () => assert.fail("nothing to read") }, [], outcomes);
});

test("a reader that left the page asks for no further page or batch", async () => {
  let left = false;
  const stopped = () => left;
  const api = dashboard([[started("a", 1)], [started("b", 2)], [started("c", 30)]]);
  const runs = api.runs;
  api.runs = async (query) => {
    const reply = await runs(query);
    left = true;
    return reply;
  };
  const day = await readDay(api, NOW, { stopped });
  assert.deepEqual(ids(day.runs), ["a"]);
  assert.equal(day.complete, false);
  assert.equal(api.asked.length, 1);

  left = false;
  const sizes = [];
  const outcomes = {};
  const reader = {
    async outcomes(batch) {
      sizes.push(batch.length);
      left = true;
      return { outcomes: Object.fromEntries(batch.map((id) => [id, { kind: "idle" }])) };
    },
  };
  await readOutcomes(reader, Array.from({ length: 450 }, (_, i) => `id${i}`), outcomes, { stopped });
  assert.deepEqual(sizes, [200]);
  assert.equal(Object.keys(outcomes).length, 200);
});

test("a refresh runs at once, then at most once per wait, and never after stop", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let now = 0;
  let reads = 0;
  const reader = throttled(async () => (reads += 1), 30000, () => now);
  reader.soon();
  reader.soon();
  t.mock.timers.tick(1);
  await settle();
  assert.equal(reads, 1);
  // Asked again a second later, it waits out the rest of the 30 seconds.
  now = 1000;
  reader.soon();
  t.mock.timers.tick(28000);
  assert.equal(reads, 1);
  now = 30000;
  t.mock.timers.tick(1000);
  await settle();
  assert.equal(reads, 2);
  reader.soon();
  reader.stop();
  reader.soon();
  t.mock.timers.tick(60000);
  await settle();
  assert.equal(reads, 2);
});

test("a refresh asked for during a slow read runs once after it, and only once", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let now = 0;
  let reads = 0;
  let finish = () => {};
  const reader = throttled(
    () => {
      reads += 1;
      return new Promise((resolve) => (finish = resolve));
    },
    100,
    () => now,
  );
  reader.soon();
  t.mock.timers.tick(1);
  assert.equal(reads, 1);
  // Events keep arriving while the read is going: no second read starts.
  reader.soon();
  reader.soon();
  now = 100;
  t.mock.timers.tick(100);
  assert.equal(reads, 1);
  // Once it ends, one more read shows what changed meanwhile.
  now = 250;
  finish();
  await settle();
  t.mock.timers.tick(1);
  assert.equal(reads, 2);
  // Nothing asked during the second read, so no third follows it.
  finish();
  await settle();
  t.mock.timers.tick(1000);
  assert.equal(reads, 2);
});
