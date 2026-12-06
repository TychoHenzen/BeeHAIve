// How the Workflows page lays out one workflow's nodes, and what it says
// about their conditions and data. Pure, so node --test covers every rule
// (tests/console-workflow-model.test.mjs).
//
// A node comes from GET /api/archon/workflows/<name>: id, kind, when,
// dependsOn, reads [{kind, source, field, where}], produces [{field, enum}]
// and children (a loop's own nodes).
import { layoutFlow } from "./flow-layout.js";

const TEST = /\$([A-Za-z_][\w-]*)\.output\.([A-Za-z_]\w*)\s*(==|!=)\s*'([^']*)'/g;
const OUTPUT = /\$([A-Za-z_][\w-]*)\.output(?:\.([A-Za-z_]\w*))?/g;

// Every `$node.output.field == 'value'` (or !=) test in a condition.
export function testsIn(when) {
  return [...String(when ?? "").matchAll(TEST)].map(([, source, field, op, value]) => ({ source, field, op, value }));
}

function said(source, field, op, value) {
  const name = `${source}.${field}`;
  if (value === "") return op === "==" ? `${name} is empty` : `${name} is set`;
  return op === "==" ? `${name} is ${value}` : `${name} is not ${value}`;
}

// A condition in words: "$pick.output.owner == 'refine' && $pick.output.flow
// != ''" reads "pick.owner is refine and pick.flow is set".
export function readableCondition(when) {
  if (!when) return "";
  return String(when)
    .replace(TEST, (_, source, field, op, value) => said(source, field, op, value))
    .replace(OUTPUT, (_, source, field) => (field ? `${source}.${field}` : `${source}'s output`))
    .replace(/\s*&&\s*/g, " and ")
    .replace(/\s*\|\|\s*/g, " or ");
}

// A lane is one branch of a decision: the nodes that run only when one
// node's output field has one value. The key reads "pick.owner = refine".
const laneKey = (test) => `${test.source}.${test.field} = ${test.value}`;

// Each node's lane, or "" for the main line. A node joins a lane when its
// condition tests a node already in that lane, when everything it waits on
// is in that one lane, or when it tests a main-line node's field for one
// value. A node that waits on two lanes, or on a lane and the main line,
// joins them back up, so it is on the main line.
export function lanesOf(nodes, rank) {
  const lane = new Map();
  const ordered = [...nodes].sort((a, b) => (rank.get(a.id) ?? 0) - (rank.get(b.id) ?? 0));
  for (const node of ordered) {
    const tests = testsIn(node.when);
    let key = tests.map((t) => lane.get(t.source)).find(Boolean) ?? "";
    const parents = (node.dependsOn ?? []).filter((id) => lane.has(id)).map((id) => lane.get(id));
    if (!key && parents.length && parents.every((p) => p && p === parents[0])) key = parents[0];
    if (!key) {
      const first = tests.find((t) => t.op === "==" && !lane.get(t.source));
      if (first) key = laneKey(first);
    }
    lane.set(node.id, key);
  }
  return lane;
}

// Lanes side by side: the main line in column 0, and each lane in the first
// column whose rows it does not share with a lane already placed there.
function columnsOf(nodes, lane, rank) {
  const spans = new Map();
  nodes.forEach((node, index) => {
    const key = lane.get(node.id);
    if (!key) return;
    const row = rank.get(node.id) ?? 0;
    const span = spans.get(key) ?? { key, first: row, last: row, order: index };
    spans.set(key, { ...span, first: Math.min(span.first, row), last: Math.max(span.last, row) });
  });
  const taken = [];
  const column = new Map([["", 0]]);
  for (const span of [...spans.values()].sort((a, b) => a.first - b.first || a.order - b.order)) {
    let at = 0;
    while (taken[at]?.some((s) => s.first <= span.last && span.first <= s.last)) at += 1;
    (taken[at] ??= []).push(span);
    column.set(span.key, at + 1);
  }
  return { column, lanes: [...spans.values()] };
}

// Where each node sits: cells of a grid, one row per rank and one column per
// lane, with each lane's first cell carrying the condition that opens it.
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
  const lane = lanesOf(shown, flow.rank);
  const { column, lanes } = columnsOf(shown, lane, flow.rank);
  const cells = new Map();
  for (const node of shown) {
    const row = flow.rank.get(node.id) ?? 0;
    const col = column.get(lane.get(node.id)) ?? 0;
    const at = `${row}:${col}`;
    if (!cells.has(at)) cells.set(at, { row, column: col, lane: lane.get(node.id), opens: "", nodes: [] });
    cells.get(at).nodes.push(node);
  }
  for (const span of lanes) {
    const cell = cells.get(`${span.first}:${column.get(span.key)}`);
    if (cell) cell.opens = span.key;
  }
  return {
    cells: [...cells.values()].sort((a, b) => a.row - b.row || a.column - b.column),
    edges: flow.edges,
    rows: Math.max(0, ...[...cells.values()].map((c) => c.row + 1)),
    columns: Math.max(1, ...[...column.values()].map((c) => c + 1)),
  };
}

// The node and every node inside it, depth first.
export function everyNode(nodes) {
  return nodes.flatMap((node) => [node, ...everyNode(node.children ?? [])]);
}

// The decisions a reader can fix to see one path: each node field that some
// condition tests, with every value either a condition tests or the field's
// output_format allows.
export function decisionsOf(nodes) {
  const all = everyNode(nodes);
  const byId = new Map(all.map((node) => [node.id, node]));
  const found = new Map();
  for (const node of all) {
    for (const test of testsIn(node.when)) {
      const key = `${test.source}.${test.field}`;
      const values = found.get(key) ?? new Set();
      if (test.value !== "") values.add(test.value);
      const field = byId.get(test.source)?.produces?.find((f) => f.field === test.field);
      for (const value of field?.enum ?? []) values.add(String(value));
      found.set(key, values);
    }
  }
  return [...found]
    .filter(([, values]) => values.size > 1)
    .map(([key, values]) => ({ key, values: [...values].sort() }));
}

// Whether a condition can still hold once some decisions are fixed. Only a
// condition made of tests joined by && is judged; any other may hold.
// ASSUMPTION: Archon reads a skipped node's output as empty, so a test of a
// left-out node's field holds only when it asks for an empty value.
function canHold(when, chosen, hidden) {
  if (!when || /\|\|/.test(when)) return true;
  return testsIn(when).every((test) => {
    const value = hidden.has(test.source) ? "" : chosen[`${test.source}.${test.field}`];
    if (value === undefined) return true;
    return test.op === "==" ? value === test.value : value !== test.value;
  });
}

// The nodes a scenario leaves out: those whose condition cannot hold, and
// those whose every dependency is left out. Leaving one out can rule out
// another, so it repeats until nothing changes.
// ASSUMPTION: a node waits on its dependencies to succeed, so it is left out
// only when all of them are; one that runs after a skip still shows.
export function hiddenBy(nodes, chosen) {
  const hidden = new Set();
  if (!Object.keys(chosen).length) return hidden;
  let changed = true;
  while (changed) {
    changed = false;
    for (const node of nodes) {
      if (hidden.has(node.id)) continue;
      const deps = (node.dependsOn ?? []).filter((id) => nodes.some((n) => n.id === id));
      if (!canHold(node.when, chosen, hidden) || (deps.length && deps.every((id) => hidden.has(id)))) {
        hidden.add(node.id);
        changed = true;
      }
    }
  }
  return hidden;
}

// For each node, the nodes that read its output, and which field each reads
// ("" for the whole output).
export function readersOf(nodes) {
  const readers = new Map();
  for (const node of everyNode(nodes)) {
    for (const ref of node.reads ?? []) {
      if (ref.kind !== "output") continue;
      const list = readers.get(ref.source) ?? [];
      const known = list.some((r) => r.node === node.id && r.field === ref.field);
      if (!known) list.push({ node: node.id, field: ref.field });
      readers.set(ref.source, list);
    }
  }
  return readers;
}

// For each artifact file, the nodes that name it: the files are how nodes
// hand each other data that does not fit in an output.
export function filesOf(nodes) {
  const files = new Map();
  for (const node of everyNode(nodes)) {
    for (const ref of node.reads ?? []) {
      if (ref.kind !== "artifact") continue;
      const list = files.get(ref.source) ?? [];
      if (!list.includes(node.id)) list.push(node.id);
      files.set(ref.source, list);
    }
  }
  return files;
}

// Archon's issues grouped by the node each names. An issue about a node of
// an included workflow carries the id Archon gave it when it opened the
// include, which names no node here, so it stays with the workflow's own.
export function issuesByNode(nodes, issues) {
  const ids = new Set(everyNode(nodes).map((node) => node.id));
  const byNode = new Map();
  const general = [];
  for (const issue of issues ?? []) {
    if (ids.has(issue.node)) byNode.set(issue.node, [...(byNode.get(issue.node) ?? []), issue]);
    else general.push(issue);
  }
  return { byNode, general };
}
