// What the Overview page shows about the last day of runs: how many did work,
// found nothing to do or failed, when each project ran them, what they cost,
// and why the failed ones failed. No DOM here, so node --test covers every
// rule (tests/console-overview-model.test.mjs).
import { isLive, toIso } from "./model.js";

export const DAY_MS = 24 * 60 * 60 * 1000;
// ASSUMPTION: about 300 runs start on a busy day here, so ten pages of 200
// cover the day several times over. A day with more says it left some out.
export const PAGE_SIZE = 200;
export const MOST_PAGES = 10;
// The outcomes endpoint takes at most this many ids per request
// (beehaiive/routes/archon_tools/outcomes.py).
export const OUTCOME_BATCH = 200;
// A lane stacks runs whose marks would touch into at most this many rows, and
// past that a mark shares the row that frees first. A burst of asks on a
// phone-wide lane needed 8 rows on a busy day here.
export const MOST_ROWS = 8;

// Every kind a run can count as here, in the order the page lists them. The
// first three are the headline: a finished run did work, found nothing to do,
// or failed.
export const KINDS = [
  { kind: "worked", label: "Did work" },
  { kind: "idle", label: "Nothing to do" },
  { kind: "failed", label: "Failed" },
  { kind: "cancelled", label: "Cancelled" },
  { kind: "running", label: "Running" },
  { kind: "paused", label: "Paused" },
  { kind: "unclear", label: "Finished, unclear" },
  { kind: "unread", label: "Not read yet" },
];
const FINISHED = new Set(["worked", "idle", "failed", "cancelled", "unclear"]);
const NO_PROJECT = "No project";

export function timeOf(value) {
  const ms = Date.parse(toIso(value) ?? "");
  return Number.isNaN(ms) ? null : ms;
}

// Whether paging can stop: the dashboard lists runs newest first, so once a
// page reaches a run older than the window, every later page is older still.
// A run with no start time says nothing about the order, so it never stops it.
export function reachedStart(page, fromMs) {
  return (
    !page?.length ||
    page.some((run) => {
      const start = timeOf(run.started_at);
      return start !== null && start < fromMs;
    })
  );
}

// The runs that started inside the window, each once, newest first. Offset
// paging can return a run twice when a new run starts between two pages.
export function windowRuns(runs, nowMs, spanMs = DAY_MS) {
  const seen = new Map();
  for (const run of runs ?? []) {
    const start = timeOf(run?.started_at);
    if (start === null || start < nowMs - spanMs || seen.has(run.id)) continue;
    seen.set(run.id, run);
  }
  return [...seen.values()].sort((a, b) => timeOf(b.started_at) - timeOf(a.started_at));
}

// What a run counts as. A finished run counts as what BeeHAIve read it did; a
// live one by Archon's status, because its outcome is not known yet. A run
// Archon has finished but BeeHAIve has not read yet counts as "unread", never
// as idle or worked.
export function overviewKind(run, outcome) {
  if (FINISHED.has(outcome?.kind)) return outcome.kind;
  if (isLive(run)) return run.status === "paused" ? "paused" : "running";
  return "unread";
}

// The dollars a run recorded, or null when it recorded none. A run with no
// cost recorded is not a run that cost nothing, so it never counts as $0.
export function costOf(run) {
  const value = run?.metadata?.total_cost_usd;
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

// One entry per run, with what it counts as and when it ran. A live run runs
// until now; a finished run with no end time is drawn as an instant.
export function overviewEntries(runs, outcomes, nowMs) {
  return (runs ?? []).map((run) => {
    const outcome = outcomes?.[run.id] ?? null;
    const start = timeOf(run.started_at) ?? nowMs;
    const end = isLive(run) ? nowMs : (timeOf(run.completed_at) ?? start);
    return {
      run,
      outcome,
      kind: overviewKind(run, outcome),
      project: run.codebase_name || NO_PROJECT,
      workflow: run.workflow_name || "unknown",
      start,
      end: Math.max(start, end),
      cost: costOf(run),
    };
  });
}

// How many runs count as each kind, and the total.
export function tally(entries) {
  const counts = Object.fromEntries(KINDS.map(({ kind }) => [kind, 0]));
  for (const entry of entries ?? []) counts[entry.kind] += 1;
  return { total: entries?.length ?? 0, counts };
}

// What the runs cost, and how many of them recorded a cost at all.
export function spendTotal(entries) {
  const priced = (entries ?? []).filter((entry) => entry.cost !== null);
  return { cost: priced.reduce((sum, entry) => sum + entry.cost, 0), priced: priced.length, runs: entries?.length ?? 0 };
}

// Spend grouped by project or workflow, most first.
export function spendBy(entries, field) {
  const groups = new Map();
  for (const entry of entries ?? []) {
    const name = entry[field];
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(entry);
  }
  return [...groups]
    .map(([name, group]) => ({ name, ...spendTotal(group) }))
    .sort((a, b) => b.cost - a.cost || b.runs - a.runs || a.name.localeCompare(b.name));
}

// "pbi-merge-queue 2, pbi-ask 1": which workflows a set of runs came from.
export function workflowCounts(entries) {
  const counts = new Map();
  for (const entry of entries) counts.set(entry.workflow, (counts.get(entry.workflow) ?? 0) + 1);
  return [...counts]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([name, count]) => `${name} ${count}`)
    .join(", ");
}

// Why the failed runs failed, one group per cause, split into causes that
// would likely pass on a retry (the network, a rate limit) and real ones. A
// cancelled run did not fail on its own, so it is left out.
export function failureCauses(entries) {
  const groups = new Map();
  for (const entry of entries ?? []) {
    if (entry.kind !== "failed") continue;
    const text = entry.outcome?.headline || "No cause recorded";
    const transient = entry.outcome?.transient === true;
    const key = `${transient} ${text}`;
    if (!groups.has(key)) groups.set(key, { text, transient, entries: [] });
    groups.get(key).entries.push(entry);
  }
  const causes = [...groups.values()]
    .map(({ text, transient, entries: group }) => ({
      text,
      transient,
      count: group.length,
      workflows: workflowCounts(group),
      runs: group.map((entry) => entry.run).sort((a, b) => timeOf(b.started_at) - timeOf(a.started_at)),
    }))
    .sort((a, b) => b.count - a.count || a.text.localeCompare(b.text));
  return { transient: causes.filter((cause) => cause.transient), real: causes.filter((cause) => !cause.transient) };
}

// One lane per project, named in order with "No project" last. Each run is a
// mark at the moment it started, x being that moment as a fraction of the
// window. A run that found nothing to do is a short tick on the lane's floor;
// every other run is a block, and blocks that would touch stack into rows.
// markMs is how much of the window one block covers on screen.
// A mark does not stretch over the run's duration: an ask waits hours for
// its answer, and one project here once had 18 runs open at the same time.
export function lanes(entries, nowMs, { spanMs = DAY_MS, markMs = spanMs / 72 } = {}) {
  const from = nowMs - spanMs;
  const byProject = new Map();
  for (const entry of entries ?? []) {
    if (!byProject.has(entry.project)) byProject.set(entry.project, []);
    byProject.get(entry.project).push(entry);
  }
  const place = (entry) => ({ entry, x: clamp((entry.start - from) / spanMs) });
  return [...byProject]
    .sort(([a], [b]) => (a === NO_PROJECT) - (b === NO_PROJECT) || a.localeCompare(b))
    .map(([name, group]) => {
      const ordered = [...group].sort((a, b) => a.start - b.start || a.run.id.localeCompare(b.run.id));
      const blocks = ordered.filter((entry) => entry.kind !== "idle");
      return {
        name,
        counts: tally(group).counts,
        idle: ordered.filter((entry) => entry.kind === "idle").map(place),
        rows: pack(blocks, markMs).map((row) => row.map(place)),
      };
    });
}

// How much of the window a mark `markPx` wide covers on a track `trackPx`
// wide. A mark's left edge sits at x * (trackPx - markPx), so the last mark
// ends at the track's right edge. A track not laid out yet gets the default.
export function markSpan(trackPx, markPx, spanMs = DAY_MS) {
  return trackPx > markPx * 2 ? (spanMs * markPx) / (trackPx - markPx) : spanMs / 72;
}

function clamp(value) {
  return Math.min(1, Math.max(0, value));
}

// Greedy interval packing: each block takes the first row it fits in, a new
// row while there are fewer than MOST_ROWS, or else the row that frees first.
function pack(blocks, markMs) {
  const rows = [];
  const ends = [];
  for (const entry of blocks) {
    const end = entry.start + markMs;
    let row = ends.findIndex((last) => last <= entry.start);
    if (row === -1 && rows.length < MOST_ROWS) {
      row = rows.length;
      rows.push([]);
      ends.push(0);
    }
    if (row === -1) row = ends.indexOf(Math.min(...ends));
    rows[row].push(entry);
    ends[row] = Math.max(ends[row], end);
  }
  return rows;
}

// Gridline positions every `everyHours` local hours across the window, each
// with its clock label, oldest first.
export function hourTicks(nowMs, { spanMs = DAY_MS, everyHours = 6 } = {}) {
  const from = nowMs - spanMs;
  const first = new Date(from);
  first.setMinutes(0, 0, 0);
  const ticks = [];
  for (let at = new Date(first); at.getTime() <= nowMs; at.setHours(at.getHours() + 1)) {
    const ms = at.getTime();
    if (ms <= from || at.getHours() % everyHours !== 0) continue;
    ticks.push({ x: (ms - from) / spanMs, label: `${String(at.getHours()).padStart(2, "0")}:00` });
  }
  return ticks;
}

// A list cut into batches of at most `size`.
export function batches(list, size = OUTCOME_BATCH) {
  const out = [];
  for (let at = 0; at < list.length; at += size) out.push(list.slice(at, at + size));
  return out;
}
