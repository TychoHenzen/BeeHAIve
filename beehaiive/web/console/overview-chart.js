// The Overview page's charts, drawn from what overview-model.js computes: a
// swimlane of each project's runs across the day, the legend that names its
// colors, and ranked bars of what each project or workflow spent. Styles are
// in overview.css.
import { formatCost, formatDuration } from "../format.js";
import { el } from "./dom.js";
import { KINDS } from "./overview-model.js";
import { outcomeLine } from "./run-outcomes.js";

const LABEL = Object.fromEntries(KINDS.map(({ kind, label }) => [kind, label]));
// A block's width plus the gap that keeps two blocks apart, in CSS pixels.
// overview.css draws a block MARK_PX - 2 wide.
export const MARK_PX = 10;

// Where a moment sits on a lane, as the --x a mark, gridline or label reads.
const at = (fraction) => `--x: ${fraction.toFixed(5)}`;

function clock(ms) {
  return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

// "3 did work, 40 nothing to do, 1 failed": the kinds a lane holds, in page order.
export function countsText(counts) {
  const parts = KINDS.filter(({ kind }) => counts[kind]).map(
    ({ kind, label }) => `${counts[kind]} ${label.toLowerCase()}`,
  );
  return parts.join(", ") || "no runs";
}

// What a run did, in the words its row on the Runs page uses.
function headline(entry) {
  return outcomeLine(entry.outcome)?.text || LABEL[entry.kind];
}

function details(entry) {
  const ran = entry.end > entry.start ? `, ran ${formatDuration((entry.end - entry.start) / 1000)}` : "";
  const cost = entry.cost === null ? "no cost recorded" : formatCost(entry.cost);
  return {
    what: `${entry.workflow}, ${LABEL[entry.kind].toLowerCase()}`,
    when: `Started ${clock(entry.start)}${ran}, ${cost}`,
  };
}

// Puts the tooltip `node` just above `mark`, centered on it but kept inside
// the chart that holds both.
function placeAbove(node, mark) {
  const box = node.parentElement.getBoundingClientRect();
  const spot = mark.getBoundingClientRect();
  const centered = spot.left + spot.width / 2 - box.left - node.offsetWidth / 2;
  node.style.left = `${Math.min(Math.max(centered, 0), box.width - node.offsetWidth)}px`;
  node.style.top = `${spot.top - box.top - node.offsetHeight - 6}px`;
}

// One tooltip a chart shares across its marks. It only repeats what the run's
// own page says, so a reader who never hovers loses nothing. Text goes in
// through textContent, because workflow names and headlines come from Archon.
export function chartTip() {
  const value = el("strong");
  const what = el("span");
  const when = el("span", { class: "muted" });
  const node = el("div", { class: "chart-tip", role: "tooltip", hidden: true }, value, what, when);
  const entries = new WeakMap();
  function show(mark) {
    const entry = entries.get(mark);
    if (!entry || !node.parentElement) return;
    const text = details(entry);
    value.textContent = headline(entry);
    what.textContent = text.what;
    when.textContent = text.when;
    node.hidden = false;
    placeAbove(node, mark);
  }
  const hide = () => (node.hidden = true);
  function follow(event) {
    const target = event.target.closest?.(".mark");
    if (target) show(target);
    else hide();
  }
  function watch(host) {
    host.addEventListener("pointerover", follow);
    host.addEventListener("focusin", follow);
    host.addEventListener("pointerleave", hide);
    host.addEventListener("focusout", hide);
  }
  return { node, watch, bind: (mark, entry) => entries.set(mark, entry) };
}

// A run on its lane, at the moment it started: a link to the run's page. A
// run that found nothing to do is a faint tick the keyboard skips, because
// the lane's counts already say how many there were.
function mark({ entry, x }, tip) {
  const idle = entry.kind === "idle";
  const node = el("a", {
    class: `mark kind-${entry.kind}`,
    href: `#/runs/${entry.run.id}`,
    style: at(x),
    tabindex: idle ? "-1" : null,
    "aria-label": `${headline(entry)}. ${details(entry).what}. ${details(entry).when}.`,
  });
  tip.bind(node, entry);
  return node;
}

// One project's lane: its name and counts over a track that holds its rows
// of blocks, with the idle ticks on the track's floor.
function lane({ name, counts, rows, idle }, ticks, tip) {
  return el(
    "section",
    { class: "lane", "aria-label": `${name}: ${countsText(counts)}` },
    el("div", { class: "lane-head" }, el("strong", {}, name), el("span", { class: "muted small" }, countsText(counts))),
    el(
      "div",
      { class: "lane-track" },
      ticks.map((tick) => el("span", { class: "lane-grid", style: at(tick.x) })),
      rows.map((row) => el("div", { class: "lane-row" }, row.map((placed) => mark(placed, tip)))),
      el("div", { class: "lane-floor" }, idle.map((placed) => mark(placed, tip))),
    ),
  );
}

// The day as one lane per project. Time runs left to right with a gridline
// every six hours; the right edge is now.
export function swimlane(drawn, ticks, tip) {
  const figure = el(
    "div",
    { class: "lanes" },
    drawn.map((each) => lane(each, ticks, tip)),
    el(
      "div",
      { class: "lane-axis", "aria-hidden": "true" },
      // A label too close to an edge would hang off it or run into "now", so
      // that gridline goes unlabelled.
      ticks
        .filter((tick) => tick.x > 0.06 && tick.x < 0.86)
        .map((tick) => el("span", { style: at(tick.x) }, tick.label)),
      el("span", { class: "lane-now" }, "now"),
    ),
    tip.node,
  );
  tip.watch(figure);
  return figure;
}

// The swimlane's colors, named. Only the kinds that appear are listed.
export function legend(counts) {
  return el(
    "ul",
    { class: "chart-legend" },
    KINDS.filter(({ kind }) => counts[kind]).map(({ kind, label }) =>
      el("li", {}, el("span", { class: `swatch kind-${kind}`, "aria-hidden": "true" }), label),
    ),
  );
}

// The swimlane's counts as a table, for a reader who cannot see the colors.
export function laneTable(drawn) {
  const shown = KINDS.filter(({ kind }) => drawn.some((lane) => lane.counts[kind]));
  return el(
    "div",
    { class: "table-scroll" },
    el(
      "table",
      { class: "lane-table" },
      el(
        "thead",
        {},
        el(
          "tr",
          {},
          el("th", { scope: "col" }, "Project"),
          shown.map(({ label }) => el("th", { scope: "col" }, label)),
        ),
      ),
      el(
        "tbody",
        {},
        drawn.map((lane) =>
          el(
            "tr",
            {},
            el("th", { scope: "row" }, lane.name),
            shown.map(({ kind }) => el("td", {}, String(lane.counts[kind]))),
          ),
        ),
      ),
    ),
  );
}

// Ranked bars of what each group spent, in one color, longest first. Each
// bar's dollars sit at its tip, and the line above it says how many of the
// group's runs recorded a cost.
export function spendBars(groups) {
  const most = Math.max(0, ...groups.map((group) => group.cost));
  return el(
    "ol",
    { class: "spend-bars" },
    groups.map((group) =>
      el(
        "li",
        {},
        el(
          "div",
          { class: "spend-name" },
          el("span", {}, group.name),
          el("span", { class: "muted small" }, pricedText(group)),
        ),
        el(
          "div",
          { class: "spend-line" },
          group.cost > 0 ? el("span", { class: "spend-bar", style: `--share: ${most ? group.cost / most : 0}` }) : null,
          el("span", { class: "spend-value" }, group.priced ? formatCost(group.cost) : "no cost recorded"),
        ),
      ),
    ),
  );
}

export function pricedText({ priced, runs }) {
  if (priced === runs) return runs === 1 ? "1 run" : `${runs} runs`;
  return `${priced} of ${runs} runs recorded a cost`;
}
