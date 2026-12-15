// Where each node of a workflow's map sits, and how its arrows run. Pure, so
// node --test covers every rule (tests/console-workflow-layout.test.mjs).
//
// The map is a tree drawn over the workflow's arrows: a node that waits on
// one node sits under it, with its own nodes under it in turn, so each branch
// keeps a block of columns to itself. A node that waits on several branches
// joins them: it sits below them, under the leftmost one it waits on, and the
// other arrows run across to it.
import { layoutFlow } from "./flow-layout.js";
import { lanesOf } from "./workflow-model.js";

// For each node the node it hangs under ("" for the top), and whether it
// joins several branches. A join hangs under the nearest node all the nodes
// it waits on come from, which is where its place is looked for.
function treeOf(shown, waitsOn, rank) {
  const parent = new Map();
  const chain = (id) => {
    const up = [];
    for (let at = id; at; at = parent.get(at)) up.push(at);
    return up;
  };
  const order = new Map(shown.map((node, index) => [node.id, index]));
  const byRank = [...shown].sort((a, b) => rank.get(a.id) - rank.get(b.id) || order.get(a.id) - order.get(b.id));
  for (const node of byRank) {
    const above = waitsOn.get(node.id);
    if (above.length < 2) {
      parent.set(node.id, above[0] ?? "");
      continue;
    }
    const others = above.slice(1).map((id) => new Set(chain(id)));
    parent.set(node.id, chain(above[0]).find((id) => others.every((set) => set.has(id))) ?? "");
  }
  const under = new Map();
  const joins = new Map();
  for (const node of shown) {
    const into = waitsOn.get(node.id).length > 1 ? joins : under;
    const at = parent.get(node.id);
    into.set(at, [...(into.get(at) ?? []), node.id]);
  }
  return { parent, under, joins };
}

const shifted = (cells, by) => cells.map((cell) => ({ ...cell, column: cell.column + by }));
const overlaps = (a, b) => a.row === b.row && a.column < b.column + b.span && b.column < a.column + a.span;
const widthOf = (cells) => Math.max(0, ...cells.map((cell) => cell.column + cell.span));

// The cells of one node and everything under it, the node in column 0. Its
// own nodes stand side by side below it, and it spans them all. Each join
// goes in the first column, from the leftmost node it waits on rightward,
// where it and what is under it fit.
function blockOf(id, tree, waitsOn, rank) {
  let cells = [];
  let width = 0;
  for (const kid of tree.under.get(id) ?? []) {
    const block = blockOf(kid, tree, waitsOn, rank);
    cells = [...cells, ...shifted(block, width)];
    width += widthOf(block);
  }
  if (id) cells.push({ id, row: rank.get(id), column: 0, span: Math.max(1, width) });
  const joins = [...(tree.joins.get(id) ?? [])].sort((a, b) => rank.get(a) - rank.get(b));
  for (const join of joins) {
    const block = blockOf(join, tree, waitsOn, rank);
    const placed = new Map(cells.map((cell) => [cell.id, cell.column]));
    let column = Math.min(...waitsOn.get(join).map((from) => placed.get(from) ?? 0));
    const fits = (at) => !shifted(block, at).some((cell) => cells.some((other) => overlaps(cell, other)));
    while (!fits(column)) column += 1;
    cells = [...cells, ...shifted(block, column)];
  }
  return cells;
}

// An arrow into a join drops straight down from the node it leaves. When a
// card stands in that path, the arrow goes around the node's block instead.
function blocked(from, to, cells) {
  return cells.some(
    (cell) =>
      cell !== from &&
      cell !== to &&
      cell.row > from.row &&
      cell.row < to.row &&
      cell.column <= from.column &&
      from.column < cell.column + cell.span,
  );
}

// A branch of a decision says the condition that opens it above its first
// node. Nodes side by side on the same condition share the first one's.
function opening(id, tree, lane) {
  const key = lane.get(id);
  const at = tree.parent.get(id);
  if (!key || lane.get(at) === key) return "";
  const beside = [...(tree.under.get(at) ?? []), ...(tree.joins.get(at) ?? [])];
  const before = beside[beside.indexOf(id) - 1];
  return before !== undefined && lane.get(before) === key ? "" : key;
}

// Where each node sits: one cell each, in a grid with one row per rank, the
// cell spanning the columns of everything under its node.
// hidden: ids a scenario leaves out; the arrows pass through them.
export function layoutWorkflow(nodes, hidden = new Set()) {
  const items = nodes.map((node, index) => ({
    id: node.id,
    name: node.id,
    deps: node.dependsOn ?? [],
    drawn: !hidden.has(node.id),
    order: index,
    branch: null,
  }));
  const flow = layoutFlow(items);
  const shown = nodes.filter((node) => !hidden.has(node.id));
  const waitsOn = new Map(shown.map((node) => [node.id, []]));
  for (const edge of flow.edges) waitsOn.get(edge.to).push(edge.from);
  const tree = treeOf(shown, waitsOn, flow.rank);
  const lane = lanesOf(shown, flow.rank);
  const byId = new Map(shown.map((node) => [node.id, node]));
  const placed = blockOf("", tree, waitsOn, flow.rank);
  const at = new Map(placed.map((cell) => [cell.id, cell]));
  const cells = placed
    .map((cell) => ({
      row: cell.row,
      column: cell.column,
      span: cell.span,
      opens: opening(cell.id, tree, lane),
      node: byId.get(cell.id),
    }))
    .sort((a, b) => a.row - b.row || a.column - b.column);
  const edges = flow.edges.map((edge) => {
    const join = waitsOn.get(edge.to).length > 1;
    return { ...edge, join, around: join && blocked(at.get(edge.from), at.get(edge.to), placed) };
  });
  return {
    cells,
    edges,
    rows: Math.max(0, ...cells.map((cell) => cell.row + 1)),
    columns: Math.max(1, widthOf(placed)),
  };
}

const CORNER = 6;
// How far above the node it enters an arrow runs across. Arrows into a join
// run lower than those from a node to its own, so the two never share a line.
const ACROSS = 18;
const ACROSS_JOIN = 9;
// How far below the node it leaves an arrow turns to go around.
const BELOW = 9;

// A path through points joined by upright and level lines, corners rounded.
function rounded(points) {
  let path = `M${points[0][0]},${points[0][1]}`;
  for (let i = 1; i < points.length - 1; i += 1) {
    const [px, py] = points[i - 1];
    const [x, y] = points[i];
    const [nx, ny] = points[i + 1];
    const r = Math.min(CORNER, Math.hypot(x - px, y - py) / 2, Math.hypot(nx - x, ny - y) / 2);
    const before = [x - Math.sign(x - px) * r, y - Math.sign(y - py) * r];
    const after = [x + Math.sign(nx - x) * r, y + Math.sign(ny - y) * r];
    path += ` L${before[0]},${before[1]} Q${x},${y} ${after[0]},${after[1]}`;
  }
  const [x, y] = points.at(-1);
  return `${path} L${x},${y}`;
}

// One arrow, from the bottom middle of a card (x1, y1) down to the top
// middle of another (x2, y2): down, across just above the card it enters,
// and down into it. One that goes around first steps out to `aside`, the
// clear strip right of the block of the node it leaves.
export function edgePath({ x1, y1, x2, y2, aside }, edge = {}) {
  const across = y2 - (edge.join ? ACROSS_JOIN : ACROSS);
  const points = [[x1, y1]];
  if (edge.around) points.push([x1, y1 + BELOW], [aside, y1 + BELOW]);
  const [x] = points.at(-1);
  if (Math.abs(x - x2) >= 1) points.push([x, across], [x2, across]);
  points.push([x2, y2]);
  return rounded(points);
}
