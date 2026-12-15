// Draws one workflow's map, laid out by workflow-layout.js: a tree with one
// row per rank, each node above the nodes that wait on it, a card per node
// and arrows behind them. A loop's card holds its own nodes as a smaller map,
// and an include's card opens the workflow it runs right there, so nothing a
// workflow does hides behind a single box.
import { el, replace } from "./dom.js";
import { arrowDefs, svgNode } from "./flowchart.js";
import { edgePath, layoutWorkflow } from "./workflow-layout.js";
import { readableCondition, readersOf } from "./workflow-model.js";
import { firstSentence, joined, KIND_LABELS, whatLine, workflowHref } from "./workflow-text.js";

const link = (name) => el("a", { href: workflowHref(name) }, name);
const worst = (issues) => (issues.some((issue) => issue.level === "error") ? "error" : "warning");

// Where a box sits inside a canvas, from layout offsets, so a zoomed chart
// (a CSS transform) measures the same as an unzoomed one.
function placeIn(node, canvas) {
  let x = 0;
  let y = 0;
  for (let at = node; at && at !== canvas; at = at.offsetParent) {
    x += at.offsetLeft;
    y += at.offsetTop;
  }
  return { x, y, w: node.offsetWidth, h: node.offsetHeight };
}

// How far right of a node's block an arrow that goes around it runs: half
// the gap between two columns.
const ASIDE = 11;

// boxes: for each node id, its card and the grid cell that holds the card. An
// arrow leaves the card and enters at the top of the cell, above the
// condition a branch's first cell carries.
function drawArrows(canvas, svg, edges, boxes) {
  const { defs, url } = arrowDefs();
  const paths = edges.flatMap((edge) => {
    const a = boxes.get(edge.from);
    const b = boxes.get(edge.to);
    if (!a || !b) return [];
    const from = placeIn(a.card, canvas);
    const block = placeIn(a.cell, canvas);
    const to = placeIn(b.card, canvas);
    const ends = {
      x1: from.x + from.w / 2,
      y1: from.y + from.h,
      x2: to.x + to.w / 2,
      y2: placeIn(b.cell, canvas).y - 2,
      aside: block.x + block.w + ASIDE,
    };
    return [svgNode("path", { d: edgePath(ends, edge), class: "flow-edge", "marker-end": url })];
  });
  svg.setAttribute("width", String(canvas.offsetWidth));
  svg.setAttribute("height", String(canvas.offsetHeight));
  svg.replaceChildren(defs, ...paths);
}

// One map's cards by node id, and how it marks where a picked node's data
// comes from and goes. A loop's nodes share their workflow's scope; an
// opened include gets a scope of its own.
function newScope(map) {
  const readers = readersOf(map.nodes);
  const cards = new Map();
  let marked = [];
  function tag(id, tone, text) {
    const card = cards.get(id);
    if (!card) return;
    card.classList.add(tone);
    card.querySelector(":scope > .wf-flow").textContent = text;
    marked.push(card);
  }
  return {
    map,
    cards,
    readers,
    clear() {
      for (const card of marked) {
        card.classList.remove("is-picked", "feeds", "fed");
        card.querySelector(":scope > .wf-flow").textContent = "";
      }
      marked = [];
    },
    pick(node) {
      this.clear();
      const fields = new Map();
      for (const ref of node.reads ?? []) {
        if (ref.kind !== "output" || ref.source === node.id) continue;
        fields.set(ref.source, [...(fields.get(ref.source) ?? []), ref.field || "all of it"]);
      }
      for (const [source, list] of fields) tag(source, "feeds", `Gives ${node.id}: ${[...new Set(list)].join(", ")}`);
      for (const [reader, list] of Map.groupBy(readers.get(node.id) ?? [], (r) => r.node)) {
        tag(reader, "fed", `Reads ${[...new Set(list.map((r) => r.field || "all of it"))].join(", ")}`);
      }
      const card = cards.get(node.id);
      if (card) {
        card.classList.add("is-picked");
        marked.push(card);
      }
    },
  };
}

function card(node, scope, options) {
  const what = whatLine(node);
  const starts = node.starts ?? [];
  const issues = options.issues?.get(node.id) ?? [];
  const pick = (event) => {
    event.stopPropagation();
    options.onPick(node, scope);
  };
  const box = el(
    "div",
    {
      class: `wf-card kind-${node.kind}`,
      "data-node": node.id,
      tabindex: "0",
      role: "button",
      onclick: pick,
      onkeydown: (event) => {
        if ((event.key !== "Enter" && event.key !== " ") || event.target !== box) return;
        // Space would also scroll the page.
        event.preventDefault();
        pick(event);
      },
    },
    el(
      "div",
      { class: "wf-card-head" },
      el("strong", {}, node.id),
      el("span", { class: "wf-kind" }, KIND_LABELS[node.kind] ?? node.kind),
      issues.length ? el("span", { class: `wf-issues tone-${worst(issues)}` }, issues.length) : null,
    ),
    what.text ? el("p", { class: "wf-what" }, what.code ? el("code", {}, what.text) : what.text) : null,
    node.why ? el("p", { class: "wf-why" }, firstSentence(node.why)) : null,
    node.when ? el("p", { class: "wf-when" }, "Only if ", readableCondition(node.when)) : null,
    starts.length
      ? el("p", { class: "wf-starts" }, "Starts ", joined(starts.map(link)), " as a run of its own")
      : null,
    el("p", { class: "wf-flow", "aria-live": "polite" }),
    node.loop ? loopFrame(node, scope, options) : null,
    node.include ? includeFrame(node, options) : null,
  );
  scope.cards.set(node.id, box);
  return box;
}

function loopFrame(node, scope, options) {
  const loop = node.loop;
  // The comment on the stop check says why the loop stops; without one, the
  // check itself is shown in words.
  const why = firstSentence(loop.untilDoc);
  const check = !why && loop.until ? readableCondition(loop.until.split("\n")[0]) : "";
  return el(
    "div",
    { class: "wf-loop" },
    el("p", { class: "wf-loop-head" }, `Repeats up to ${loop.max ?? "?"} times.`),
    why ? el("p", { class: "wf-why" }, why) : null,
    check ? el("p", { class: "wf-when" }, "It stops when ", el("code", {}, check), ".") : null,
    grid(node.children ?? [], scope, options),
  );
}

function includeFrame(node, options) {
  const name = node.include.workflow;
  const given = Object.entries(node.include.with ?? {});
  const holder = el("div", { class: "wf-include-body" });
  // Which includes are open is kept by the page, so a redraw reopens them.
  const openKey = [...options.chain, node.id].join("/");
  let open = false;
  let dispose = () => {};
  // Counts each show and the frame's end, so a read that finishes after the
  // reader closed the include, or after a redraw, draws nothing.
  let shown = 0;
  const toggle = el("button", { type: "button", class: "linklike" }, `Show ${name} here`);
  async function show(on) {
    const mine = ++shown;
    open = on;
    if (on) options.opened?.add(openKey);
    else options.opened?.delete(openKey);
    toggle.textContent = open ? `Hide ${name}` : `Show ${name} here`;
    dispose();
    dispose = () => {};
    if (!open) return replace(holder);
    if (options.chain.includes(name)) {
      const note = `${name} is already open above, so it includes itself.`;
      return replace(holder, el("p", { class: "notice warn" }, note));
    }
    replace(holder, el("p", { class: "notice muted" }, `Reading ${name}...`));
    try {
      const loaded = await options.loadMap(name);
      if (mine !== shown) return;
      // The scenario and Archon's issues belong to the outer workflow's ids.
      const inner = workflowGraph(loaded, { ...options, chain: [...options.chain, name], hidden: null, issues: null });
      dispose = inner.dispose;
      replace(holder, inner.element);
    } catch (error) {
      if (mine !== shown) return;
      replace(holder, el("p", { class: "notice error" }, `${name} could not be read: ${error.message}`));
    }
  }
  toggle.addEventListener("click", (event) => {
    event.stopPropagation();
    show(!open);
  });
  if (options.opened?.has(openKey)) show(true);
  options.disposers.push(() => {
    shown += 1;
    dispose();
  });
  return el(
    "div",
    { class: "wf-include", onclick: (event) => event.stopPropagation() },
    given.length
      ? el(
          "ul",
          { class: "wf-with" },
          given.map(([key, value]) => el("li", {}, el("code", {}, key), " = ", readableCondition(value))),
        )
      : null,
    el("div", { class: "row" }, toggle, el("a", { href: workflowHref(name) }, "Open on its own page")),
    holder,
  );
}

// One grid of cards and its arrow layer. The arrows are measured from the
// cards, so they are drawn once laid out and again whenever the grid resizes.
function grid(nodes, scope, options) {
  const layout = layoutWorkflow(nodes, options.hidden ?? new Set());
  const svg = svgNode("svg", { class: "flow-edges", "aria-hidden": "true" });
  const own = new Map();
  const canvas = el(
    "div",
    { class: "wf-canvas", style: `grid-template-columns: repeat(${layout.columns}, max-content)` },
    svg,
    layout.cells.map((cell) => {
      const box = card(cell.node, scope, options);
      const holder = el(
        "div",
        { class: "wf-cell", style: `grid-row: ${cell.row + 1}; grid-column: ${cell.column + 1} / span ${cell.span}` },
        cell.opens ? el("p", { class: "wf-lane" }, "When ", readableCondition(laneCondition(cell.opens))) : null,
        box,
      );
      own.set(cell.node.id, { card: box, cell: holder });
      return holder;
    }),
  );
  const redraw = () => drawArrows(canvas, svg, layout.edges, own);
  const watcher = new ResizeObserver(redraw);
  watcher.observe(canvas);
  options.disposers.push(() => watcher.disconnect());
  return canvas;
}

// A lane key "pick.owner = refine" as the condition that opens the lane.
function laneCondition(key) {
  const [name, value] = key.split(" = ");
  const [source, field] = name.split(".");
  return `$${source}.output.${field} == '${value}'`;
}

// options: onPick(node, scope) when a card is picked, loadMap(name) for an
// include, hidden ids a scenario leaves out, issues by node id, opened (a Set
// the page keeps of the includes open in place), and chain, the workflows
// already open above this one.
export function workflowGraph(map, options) {
  const disposers = [];
  const scope = newScope(map);
  const element = grid(map.nodes, scope, { chain: [map.name], ...options, disposers });
  return { element, scope, dispose: () => disposers.splice(0).forEach((undo) => undo()) };
}
