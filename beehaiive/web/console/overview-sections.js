// The Overview page's sections, drawn from one day's entries: the headline
// tiles, when each project ran, what each project and workflow spent, and why
// runs failed. The numbers come from overview-model.js, the charts from
// overview-chart.js, and the styles from overview.css.
import { formatCost } from "../format.js";
import { el, link, notice, section, short } from "./dom.js";
import { chartTip, countsText, laneTable, legend, MARK_PX, pricedText, spendBars, swimlane } from "./overview-chart.js";
import {
  failureCauses,
  hourTicks,
  lanes,
  markSpan,
  MOST_PAGES,
  PAGE_SIZE,
  spendBy,
  spendTotal,
  tally,
} from "./overview-model.js";

// A failure cause links this many of its runs; the Runs page has the rest.
const RUN_LINKS = 5;
const HEADLINE = new Set(["worked", "scripted", "idle", "failed"]);

function tile({ kind, label, value, note }) {
  return el(
    "div",
    { class: "tile" },
    el("span", { class: "tile-label" }, el("span", { class: `swatch kind-${kind}`, "aria-hidden": "true" }), label),
    el("span", { class: "tile-value" }, value),
    el("span", { class: "muted small" }, note),
  );
}

// The headline: what the finished runs did, and what they cost. The kinds
// that are not a headline, such as running or cancelled, follow in one line.
function tiles({ total, counts }, spend, causes) {
  const retry = causes.transient.reduce((sum, cause) => sum + cause.count, 0);
  const rest = Object.fromEntries(Object.entries(counts).filter(([kind]) => !HEADLINE.has(kind)));
  const others = Object.values(rest).some(Boolean) ? `Besides these: ${countsText(rest)}.` : null;
  const failedNote = counts.failed ? `${retry} would likely pass on a retry` : "no failures";
  return [
    el(
      "div",
      { class: "tiles" },
      tile({ kind: "worked", label: "Did work", value: String(counts.worked), note: `of ${total} runs, with a model` }),
      tile({ kind: "scripted", label: "Script only", value: String(counts.scripted), note: "did something, called no model" }),
      tile({ kind: "idle", label: "Nothing to do", value: String(counts.idle), note: "checked and found no work" }),
      tile({ kind: "failed", label: "Failed", value: String(counts.failed), note: failedNote }),
      tile({
        kind: "spend",
        label: "Spent",
        value: spend.priced ? formatCost(spend.cost) : "not recorded",
        note: pricedText(spend),
      }),
    ),
    others ? el("p", { class: "muted small tiles-rest" }, others) : null,
  ];
}

// When each project ran: the swimlane with its legend and table view. The
// table's open state is the caller's, so a redraw keeps it.
function daySection(entries, nowMs, { trackPx, complete, tableOpen, onTableToggle }) {
  const drawn = lanes(entries, nowMs, { markMs: markSpan(trackPx, MARK_PX) });
  const { counts } = tally(entries);
  const table = el(
    "details",
    { class: "table-view", open: tableOpen, ontoggle: () => onTableToggle(table.open) },
    el("summary", {}, "Show as a table"),
    laneTable(drawn),
  );
  return section(
    "When each project ran",
    el(
      "p",
      { class: "muted small" },
      "Each block is a run, placed at the time it started; " +
        "point at one to see how long it ran, or open it to see what it did.",
      " The ticks along each lane's floor are checks that found nothing to do.",
    ),
    entries.length
      ? [legend(counts), swimlane(drawn, hourTicks(nowMs), chartTip()), table]
      : notice("No run started in the last 24 hours."),
    complete
      ? null
      : notice(
          `More than ${MOST_PAGES * PAGE_SIZE} runs started in the last 24 hours, so the oldest are left out.`,
          "warn",
        ),
    el("p", { class: "muted small" }, "Every run is listed on the ", link("/runs", "Runs page"), "."),
  );
}

function causeRuns(runs) {
  return el(
    "div",
    { class: "cause-runs small" },
    runs.slice(0, RUN_LINKS).map((run) => link(`/runs/${run.id}`, el("code", {}, short(run.id)))),
    runs.length > RUN_LINKS ? el("span", { class: "muted" }, `and ${runs.length - RUN_LINKS} more`) : null,
  );
}

function causeList(causes) {
  if (!causes.length) return notice("None in the last 24 hours.");
  return el(
    "ol",
    { class: "cause-list" },
    causes.map((cause) =>
      el(
        "li",
        {},
        el("span", { class: "cause-count", title: `${cause.count} runs` }, String(cause.count)),
        el(
          "div",
          { class: "cause-body" },
          el("div", { class: "cause-text" }, cause.text),
          el("div", { class: "muted small" }, cause.workflows),
          causeRuns(cause.runs),
        ),
      ),
    ),
  );
}

// Failures that would likely pass on a retry sit apart from the ones that
// need a person to look, so a bad network hour does not hide a real bug.
const CAUSE_GROUPS = [
  {
    key: "transient",
    tone: "transient",
    title: "Would likely pass on a retry",
    explanation: "GitHub or the model API could not be reached, or a rate limit ran out.",
  },
  {
    key: "real",
    tone: "failed",
    title: "Needs a look",
    explanation: "The work itself failed, so running it again would likely fail the same way.",
  },
];

function causesView(causes) {
  return el(
    "div",
    { class: "causes" },
    CAUSE_GROUPS.map(({ key, tone, title, explanation }) =>
      el(
        "section",
        { class: "cause-group" },
        el("h3", {}, el("span", { class: `pill tone-${tone}` }, title)),
        el("p", { class: "muted small" }, explanation),
        causeList(causes[key]),
      ),
    ),
  );
}

// Every section of the page, in order. `layout` carries what the drawing
// needs from the page: how wide a lane's track is, whether the day was read
// in full, and the table view's open state.
export function overviewSections(entries, nowMs, layout) {
  const count = tally(entries);
  const causes = failureCauses(entries);
  return [
    tiles(count, spendTotal(entries), causes),
    daySection(entries, nowMs, layout),
    el(
      "div",
      { class: "overview-pair" },
      section("Spend by project", spendBars(spendBy(entries, "project"))),
      section("Spend by workflow", spendBars(spendBy(entries, "workflow"))),
    ),
    section("Why runs failed", causesView(causes)),
  ];
}
