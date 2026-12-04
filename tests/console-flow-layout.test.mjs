import assert from "node:assert/strict";
import { test } from "node:test";

import { layoutFlow } from "../beehaiive/web/console/flow-layout.js";

// One step: ran unless a branch condition (or null for a cascade) is given.
const ran = (id, deps, order) => ({ id, name: id, deps, drawn: true, order, branch: null });
const skipped = (id, deps, order, branch = null) => ({ id, name: id, deps, drawn: false, order, branch });
const arrows = (layout) => layout.edges.map((e) => `${e.from}>${e.to}`);

test("an arrow passes through skipped steps to the step that ran", () => {
  const layout = layoutFlow([
    ran("route", [], 0),
    skipped("assess", ["route"], 1, "route.action == 'assess'"),
    skipped("fit", ["route", "assess"], 2),
    ran("pick", ["route", "fit"], 3),
  ]);
  assert.deepEqual(arrows(layout), ["route>pick"]);
  assert.deepEqual([...layout.rank], [["route", 0], ["pick", 1]]);
});

test("a step that waits on many earlier steps shows only the last one", () => {
  const layout = layoutFlow([
    ran("pick", [], 0),
    ran("start", ["pick"], 1),
    ran("state", ["pick", "start"], 2),
    ran("step", ["pick", "start", "state"], 3),
  ]);
  assert.deepEqual(arrows(layout), ["pick>start", "start>state", "state>step"]);
  assert.equal(layout.rank.get("step"), 3);
});

test("steps that start together share a row", () => {
  const layout = layoutFlow([
    ran("preflight", [], 0),
    ran("pick", ["preflight"], 1),
    ran("reask", ["preflight"], 2),
    ran("close", ["pick", "reask"], 3),
  ]);
  assert.deepEqual(arrows(layout), ["preflight>pick", "preflight>reask", "pick>close", "reask>close"]);
  assert.equal(layout.rank.get("pick"), layout.rank.get("reask"));
  assert.equal(layout.rank.get("close"), 2);
});

test("a step with no definition follows the step that started before it", () => {
  const layout = layoutFlow([ran("b", null, 1), ran("a", null, 0), ran("c", ["a"], 2)]);
  assert.deepEqual(arrows(layout), ["a>b", "a>c"]);
  assert.equal(layout.rank.get("b"), 1);
});

test("a branch not taken sits beside the latest step it waited on, and cascades are counted", () => {
  const layout = layoutFlow([
    ran("route", [], 0),
    ran("pick", ["route"], 1),
    skipped("refine", ["pick"], 2, "pick.owner == 'refine'"),
    skipped("start", ["pick"], 3, "pick.owner == 'start'"),
    skipped("assess", ["route", "pick"], 4, "route.action == 'assess'"),
    skipped("approval", ["pick", "refine"], 5, "refine.outcome == 'advanced'"),
    skipped("submit", ["refine"], 6, null),
    skipped("plans", ["start"], 7, "start.outcome == 'ready'"),
  ]);
  assert.deepEqual(layout.stubs, [
    {
      parent: "pick",
      rank: 1,
      branches: [
        { when: "pick.owner == 'refine'", names: ["refine"] },
        { when: "pick.owner == 'start'", names: ["start"] },
        { when: "route.action == 'assess'", names: ["assess"] },
        { when: "refine.outcome == 'advanced'", names: ["approval"] },
      ],
    },
  ]);
  // submit is a cascade and plans waited on nothing that ran.
  assert.equal(layout.hidden, 2);
});

test("steps skipped on the same condition share one line", () => {
  const layout = layoutFlow([
    ran("settle", [], 0),
    skipped("resolve", ["settle"], 1, "settle.decision == 'resolve'"),
    skipped("act", ["settle", "resolve"], 2, "settle.decision == 'resolve'"),
  ]);
  assert.deepEqual(layout.stubs[0].branches, [{ when: "settle.decision == 'resolve'", names: ["resolve", "act"] }]);
});

test("a dependency on a step the scope never reached draws nothing", () => {
  const layout = layoutFlow([ran("a", ["gone"], 0), skipped("loop", ["loop"], 1, null), ran("b", ["loop", "a"], 2)]);
  assert.deepEqual(arrows(layout), ["a>b"]);
  assert.equal(layout.rank.get("a"), 0);
});
