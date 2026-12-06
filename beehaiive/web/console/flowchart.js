// Draws one flow, from run-graph.js or session-flow.js: a row of step cards
// per rank, top to bottom, joined by arrows. A loop's card opens its rounds
// below the chart, each round a flowchart of its own (flow-panel.js keeps
// which are open, and keeps the reader's place in each chart by its key).
import { formatCost, formatDuration, plural } from "../format.js";
import { el } from "./dom.js";

const SVG = "http://www.w3.org/2000/svg";
const KINDS = { agent: "Agent", loop_group: "Loop", wait: "Waits on you", exec: "Script" };
const LINES_SHOWN = 2;
const EDGES = new WeakMap();
let markers = 0;

const elapsed = (started) => `${formatDuration(Math.max(0, Date.now() - started) / 1000)} so far`;

// A running step's time counts up between redraws: tickElapsed rewrites it.
function timing(card) {
  if (card.durationMs != null) return card.durationMs < 1000 ? "<1s" : formatDuration(card.durationMs / 1000);
  const started = Date.parse(card.startedAt ?? "");
  return card.state === "running" && !Number.isNaN(started)
    ? el("span", { "data-since": String(started) }, elapsed(started))
    : "";
}

export function tickElapsed(root) {
  for (const span of root.querySelectorAll("[data-since]")) span.textContent = elapsed(Number(span.dataset.since));
}

function facts(card) {
  const parts = [timing(card), card.turns == null ? "" : plural(card.turns, "turn"), formatCost(card.cost)];
  if (card.attempts > 1) parts.push(`${card.attempts} attempts`);
  return parts.filter(Boolean).flatMap((part, i) => (i ? [", ", part] : [part]));
}

// A short list that folds what is past its first few items.
function clipped(items, shown = LINES_SHOWN) {
  if (!items.length) return null;
  const rest = items.slice(shown);
  return [
    el("ul", { class: "flow-list" }, items.slice(0, shown)),
    rest.length
      ? el(
          "details",
          { class: "flow-more" },
          el("summary", {}, `${rest.length} more`),
          el("ul", { class: "flow-list" }, rest),
        )
      : null,
  ];
}

// The session flow page: a whole session, or one subagent in it.
const sessionHref = (session, agent) =>
  `#/session/${encodeURIComponent(session)}${agent ? `/${encodeURIComponent(agent)}` : ""}`;

function stepCard(card, group) {
  const meta = facts(card);
  return el(
    "div",
    { class: `flow-card state-${card.state} kind-${card.kind}`, "data-node": card.id },
    el(
      "div",
      { class: "flow-card-head" },
      el("span", { class: "dot", title: card.state }),
      el("strong", {}, card.name),
      KINDS[card.kind] ? el("span", { class: "flow-kind" }, KINDS[card.kind]) : null,
    ),
    meta.length ? el("div", { class: "flow-meta" }, meta) : null,
    // A line is text, or {text, sessionId, agentId} for a subagent to open.
    clipped(
      (card.lines ?? []).map((line) =>
        el(
          "li",
          {},
          typeof line === "string" ? line : el("a", { href: sessionHref(line.sessionId, line.agentId) }, line.text),
        ),
      ),
    ),
    card.error ? el("p", { class: "flow-error" }, card.error) : null,
    card.sessionId
      ? el("a", { class: "flow-link", href: sessionHref(card.sessionId, card.agentId) }, "See what it did")
      : null,
    card.rounds && group
      ? el(
          "button",
          { type: "button", class: "linklike flow-link", "aria-expanded": String(group.open), onclick: group.toggle },
          card.rounds.length
            ? `${group.open ? "Hide" : "Show"} ${plural(card.rounds.length, "round")}`
            : "No rounds yet",
        )
      : null,
  );
}

function branchLine(branch) {
  return el(
    "li",
    {},
    el("span", { class: "flow-skip-names" }, branch.names.join(", ")),
    " if ",
    el("code", {}, branch.when),
  );
}

function stubCard(stub) {
  return el(
    "div",
    { class: "flow-card flow-stub", "data-node": `stub:${stub.parent}` },
    el("div", { class: "flow-meta" }, "Not taken"),
    clipped(stub.branches.map(branchLine)),
  );
}

// The steps that ran fill the first column, one row per rank, so the main
// line stays straight; the branches not taken sit in a second column beside
// the step that decided them. groups(card) answers {open, toggle} for a
// loop's card. key names the chart, so a redraw of the same chart can put
// the reader back where they were.
export function flowChart(flow, groups, key) {
  const ranks = [...new Set(flow.cards.map((card) => card.rank))].sort((a, b) => a - b);
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("class", "flow-edges");
  svg.setAttribute("aria-hidden", "true");
  const canvas = el(
    "div",
    { class: `flow-canvas${flow.stubs.length ? " has-side" : ""}` },
    svg,
    ranks.map((rank, row) => [
      el(
        "div",
        { class: "flow-rank", style: `grid-row: ${row + 1}` },
        flow.cards.filter((c) => c.rank === rank).map((c) => stepCard(c, c.rounds ? groups(c) : null)),
      ),
      flow.stubs.length
        ? el(
            "div",
            { class: "flow-side", style: `grid-row: ${row + 1}` },
            flow.stubs.filter((s) => s.rank === rank).map(stubCard),
          )
        : null,
    ]),
  );
  EDGES.set(canvas, [
    ...flow.edges,
    ...flow.stubs.map((s) => ({ from: s.parent, to: `stub:${s.parent}`, stub: true })),
  ]);
  return el("div", { class: "flow-scroll", "data-key": key }, canvas);
}

export function svgNode(tag, attrs) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

// An arrowhead for one SVG layer: its <defs>, and the marker-end that uses it.
// Each layer gets its own id, so a chart drawn twice never shares one.
export function arrowDefs() {
  markers += 1;
  const marker = svgNode("marker", {
    id: `flow-arrow-${markers}`,
    viewBox: "0 0 8 8",
    refX: "7",
    refY: "4",
    markerWidth: "7",
    markerHeight: "7",
    orient: "auto",
  });
  marker.append(svgNode("path", { d: "M0,0 L8,4 L0,8 z" }));
  const defs = svgNode("defs", {});
  defs.append(marker);
  return { defs, url: `url(#flow-arrow-${markers})` };
}

// A downward arrow from the bottom middle of one box to the top middle of
// another, both {x, y, w, h} in the layer's own coordinates.
export function downPath(a, b) {
  const x1 = a.x + a.w / 2;
  const y1 = a.y + a.h;
  const x2 = b.x + b.w / 2;
  const y2 = b.y - 2;
  const bend = Math.max(12, (y2 - y1) / 2);
  return `M${x1},${y1} C${x1},${y1 + bend} ${x2},${y2 - bend} ${x2},${y2}`;
}

// The arrows are measured from the cards, so they are drawn after layout and
// again whenever the chart changes size.
export function drawEdges(canvas) {
  const edges = EDGES.get(canvas);
  const svg = canvas.firstElementChild;
  const box = canvas.getBoundingClientRect();
  if (!edges || !box.width) return;
  const cards = new Map(
    [...canvas.querySelectorAll(":scope > div > [data-node]")].map((n) => [n.dataset.node, n.getBoundingClientRect()]),
  );
  const { defs, url } = arrowDefs();
  const paths = edges.flatMap(({ from, to, stub }) => {
    const a = cards.get(from);
    const b = cards.get(to);
    if (!a || !b) return [];
    let d;
    if (stub) {
      // Sideways, from the deciding step to the branches beside it.
      const x1 = a.right - box.left;
      const y1 = a.top + Math.min(a.height / 2, 22) - box.top;
      const x2 = b.left - box.left - 2;
      const y2 = b.top + Math.min(b.height / 2, 22) - box.top;
      const bend = Math.max(12, (x2 - x1) / 2);
      d = `M${x1},${y1} C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}`;
    } else {
      const own = (r) => ({ x: r.left - box.left, y: r.top - box.top, w: r.width, h: r.height });
      d = downPath(own(a), own(b));
    }
    return [
      svgNode("path", {
        d,
        class: stub ? "flow-edge flow-edge-stub" : "flow-edge",
        "marker-end": url,
      }),
    ];
  });
  svg.setAttribute("width", String(box.width));
  svg.setAttribute("height", String(box.height));
  svg.replaceChildren(defs, ...paths);
}
