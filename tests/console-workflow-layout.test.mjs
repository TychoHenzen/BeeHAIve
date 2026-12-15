import assert from "node:assert/strict";
import { test } from "node:test";

import { edgePath, layoutWorkflow } from "../beehaiive/web/console/workflow-layout.js";

// One node as GET /api/archon/workflows/<name> gives it, with only what the layout reads.
const node = (id, dependsOn = [], when = "") => ({ id, dependsOn, when });
// Each cell as "row:column id", with "xN" after a column the cell spans N of.
const cellsOf = (layout) =>
  layout.cells.map((c) => `${c.row}:${c.column}${c.span > 1 ? `x${c.span}` : ""} ${c.node.id}`);
// Each arrow as "from>to", with "+" for one into a join and "~" for one that goes around.
const arrows = (layout) => layout.edges.map((e) => `${e.from}>${e.to}${e.join ? "+" : ""}${e.around ? "~" : ""}`);
const opened = (layout) => layout.cells.filter((c) => c.opens).map((c) => `${c.node.id}: ${c.opens}`);

// A decision on pick.owner: two branches of two nodes each, joined again by close.
const BRANCHES = [
  node("pick"),
  node("refine", ["pick"], "$pick.output.owner == 'refine'"),
  node("start", ["pick"], "$pick.output.owner == 'start'"),
  node("refine-2", ["refine"]),
  node("start-2", ["start"]),
  node("close", ["refine-2", "start-2"]),
];

test("layoutWorkflow puts each node under the one it waits on, the branches side by side", () => {
  const layout = layoutWorkflow(BRANCHES);
  assert.deepEqual(cellsOf(layout), [
    "0:0x2 pick",
    "1:0 refine",
    "1:1 start",
    "2:0 refine-2",
    "2:1 start-2",
    "3:0 close",
  ]);
  assert.equal(layout.rows, 4);
  assert.equal(layout.columns, 2);
});

test("layoutWorkflow puts a join under the leftmost node it waits on and marks its arrows", () => {
  assert.deepEqual(arrows(layoutWorkflow(BRANCHES)), [
    "pick>refine",
    "pick>start",
    "refine>refine-2",
    "start>start-2",
    "refine-2>close+",
    "start-2>close+",
  ]);
});

test("layoutWorkflow says the condition that opens a branch on its first node only", () => {
  assert.deepEqual(opened(layoutWorkflow(BRANCHES)), ["refine: pick.owner = refine", "start: pick.owner = start"]);
});

test("layoutWorkflow lets nodes side by side on one condition share the first one's", () => {
  const layout = layoutWorkflow([
    node("pick"),
    node("plain", ["pick"], "$pick.output.owner == 'build' && $pick.output.how == 'plain'"),
    node("tdd", ["pick"], "$pick.output.owner == 'build' && $pick.output.how == 'tdd'"),
    node("review", ["pick"], "$pick.output.owner == 'review'"),
  ]);
  assert.deepEqual(cellsOf(layout), ["0:0x3 pick", "1:0 plain", "1:1 tdd", "1:2 review"]);
  assert.deepEqual(opened(layout), ["plain: pick.owner = build", "review: pick.owner = review"]);
});

test("layoutWorkflow keeps each node's own nodes under it, however a condition names them", () => {
  // The nodes under checkout test pick, not checkout; they still belong under checkout.
  const layout = layoutWorkflow([
    node("pick"),
    node("checkout", ["pick"], "$pick.output.branch != ''"),
    node("refine", ["pick"], "$pick.output.owner == 'refine'"),
    node("submit", ["checkout"], "$pick.output.owner == 'submit'"),
    node("fix", ["checkout"], "$pick.output.owner == 'fix'"),
    node("fix-2", ["fix"]),
  ]);
  assert.deepEqual(cellsOf(layout), [
    "0:0x3 pick",
    "1:0x2 checkout",
    "1:2 refine",
    "2:0 submit",
    "2:1 fix",
    "3:1 fix-2",
  ]);
});

test("layoutWorkflow moves a join right until it and what is under it fit", () => {
  // join waits on a and on c, and a's column is taken on join's row by b-2.
  const layout = layoutWorkflow([
    node("top"),
    node("a", ["top"]),
    node("b", ["a"]),
    node("b-2", ["b"]),
    node("c", ["top"]),
    node("c-2", ["c"]),
    node("join", ["a", "c-2"]),
  ]);
  assert.deepEqual(cellsOf(layout), ["0:0x2 top", "1:0 a", "1:1 c", "2:0 b", "2:1 c-2", "3:0 b-2", "3:1 join"]);
  // a's arrow to join would drop through b, so it goes around.
  assert.deepEqual(arrows(layout).slice(-2), ["a>join+~", "c-2>join+"]);
});

test("layoutWorkflow stands nodes that wait on nothing side by side", () => {
  const layout = layoutWorkflow([node("a"), node("b"), node("both", ["a", "b"])]);
  assert.deepEqual(cellsOf(layout), ["0:0 a", "0:1 b", "1:0 both"]);
});

test("layoutWorkflow leaves hidden nodes out of the cells and draws arrows through them", () => {
  const layout = layoutWorkflow(BRANCHES, new Set(["start", "start-2"]));
  assert.deepEqual(cellsOf(layout), ["0:0 pick", "1:0 refine", "2:0 refine-2", "3:0 close"]);
  assert.deepEqual(arrows(layout), ["pick>refine", "refine>refine-2", "refine-2>close"]);
  assert.equal(layout.columns, 1);
});

test("layoutWorkflow of no nodes is an empty grid of one column", () => {
  assert.deepEqual(layoutWorkflow([]), { cells: [], edges: [], rows: 0, columns: 1 });
});

test("edgePath is a straight line between a card and the one right under it", () => {
  assert.equal(edgePath({ x1: 50, y1: 100, x2: 50, y2: 140, aside: 200 }), "M50,100 L50,140");
});

test("edgePath goes down, across above the card it enters and down, with rounded corners", () => {
  assert.equal(
    edgePath({ x1: 50, y1: 100, x2: 300, y2: 140, aside: 200 }),
    "M50,100 L50,116 Q50,122 56,122 L294,122 Q300,122 300,128 L300,140",
  );
});

test("edgePath runs an arrow into a join across closer to the card than one to a node's own", () => {
  assert.equal(
    edgePath({ x1: 300, y1: 100, x2: 50, y2: 200, aside: 400 }, { join: true }),
    "M300,100 L300,185 Q300,191 294,191 L54.5,191 Q50,191 50,195.5 L50,200",
  );
});

test("edgePath steps out to the side before it drops when it goes around", () => {
  assert.equal(
    edgePath({ x1: 50, y1: 100, x2: 300, y2: 400, aside: 120 }, { join: true, around: true }),
    "M50,100 L50,104.5 Q50,109 54.5,109 L114,109 Q120,109 120,115 L120,385 Q120,391 126,391 L295.5,391 Q300,391 300,395.5 L300,400",
  );
});
