// The last day of runs at a glance: how many did work, found nothing to do or
// failed, when each project ran them, what they cost, and why runs failed.
// overview-reader.js reads the day and overview-sections.js draws it.
import { el, notice, replace } from "../dom.js";
import { overviewEntries, windowRuns } from "../overview-model.js";
import { readDay, readOutcomes, throttled } from "../overview-reader.js";
import { overviewSections } from "../overview-sections.js";
import { outcomesToRead } from "../run-outcomes.js";

// Runs send live events every few seconds while they work, so the page reads
// the day again at most this often. A timer slides the window once a minute.
const REFRESH_MS = 30000;
const SLIDE_MS = 60000;
// A lane's track is this much narrower than the page body: the panel's
// padding and border on both sides.
const PANEL_INSET = 36;
// Past this many runs to read, the stamp says the page is still reading.
const SLOW_READ = 20;

function clock(ms) {
  return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

// What a draw depends on. The window slides once a minute, so the page
// redraws then, and otherwise only when a run starts, ends or is read, or
// the lanes change width enough to stack their marks differently.
function signature({ entries, nowMs, trackPx, complete }) {
  return JSON.stringify([
    Math.floor(nowMs / SLIDE_MS),
    Math.round(trackPx / 20),
    complete,
    entries.map((e) => [
      e.run.id,
      e.kind,
      e.cost,
      e.run.completed_at ?? null,
      e.outcome?.headline ?? null,
      e.outcome?.transient ?? null,
    ]),
  ]);
}

// How to find what the keyboard is on inside body again after a redraw
// replaces it: a run's mark by its link (the nth one, as the table view may
// link the same run), or the table's toggle.
function focusFinder(body) {
  const active = document.activeElement;
  if (!active || active === body || !body.contains(active)) return () => null;
  const href = active.getAttribute("href");
  if (href !== null) {
    const same = () => [...body.querySelectorAll("a[href]")].filter((a) => a.getAttribute("href") === href);
    const nth = same().indexOf(active);
    return () => same()[nth] ?? null;
  }
  if (active.matches("details.table-view > summary")) return () => body.querySelector("details.table-view > summary");
  return () => null;
}

// The page: its heading with a status line, and a body that draws the day's
// runs, skipping a draw that would change nothing.
function overviewPage() {
  const day = { runs: [], outcomes: {}, complete: true };
  const stamp = el("p", { class: "muted small", role: "status" }, "Reading the last 24 hours of runs...");
  const body = el("div", { class: "overview" });
  const head = el(
    "div",
    { class: "page-head" },
    el("h1", {}, "Overview"),
    el("p", { class: "muted" }, "What every project's runs did in the last 24 hours."),
    stamp,
  );
  let drawn = "";
  let tableOpen = false;
  const page = {
    day,
    head,
    body,
    stopped: false,
    drawn: () => drawn !== "",
    say(text) {
      stamp.textContent = text;
    },
    draw() {
      if (page.stopped) return;
      const nowMs = Date.now();
      const entries = overviewEntries(windowRuns(day.runs, nowMs), day.outcomes, nowMs);
      // Marks stack into rows by how much time one covers, which depends on
      // how wide the lanes are drawn.
      const trackPx = body.querySelector(".lane-track")?.clientWidth || body.clientWidth - PANEL_INSET;
      const next = signature({ entries, nowMs, trackPx, complete: day.complete });
      if (next === drawn) return;
      drawn = next;
      const onTableToggle = (open) => (tableOpen = open);
      // The window slides every minute, so a keyboard reader on a mark
      // would otherwise lose their place once a minute.
      const focused = focusFinder(body);
      replace(body, overviewSections(entries, nowMs, { trackPx, complete: day.complete, tableOpen, onTableToggle }));
      focused()?.focus({ preventScroll: true });
    },
  };
  return page;
}

// Reads the day's runs and draws them, then reads what the finished ones did
// and draws again after each batch. A failed read keeps what is drawn and
// says so in the status line. Once the reader leaves the page, the reads
// stop asking Archon for more.
async function refresh(api, page) {
  const stopped = () => page.stopped;
  try {
    const day = await readDay(api, Date.now(), { stopped });
    if (stopped()) return;
    Object.assign(page.day, day);
    page.draw();
    const ids = outcomesToRead(windowRuns(page.day.runs, Date.now()), page.day.outcomes);
    if (ids.length > SLOW_READ) page.say(`Reading what ${ids.length} runs did...`);
    await readOutcomes(api, ids, page.day.outcomes, { onBatch: page.draw, stopped });
    page.say(`Updated at ${clock(Date.now())}.`);
  } catch (error) {
    if (stopped()) return;
    if (!page.drawn()) replace(page.body, notice(`Archon did not answer: ${error.message}`, "error"));
    page.say(`Could not refresh at ${clock(Date.now())}: ${error.message}`);
  }
}

export default {
  id: "overview",
  title: "Overview",
  nav: true,
  match: (path) => (path === "/" || path === "/overview" ? {} : null),
  mount(root, _params, ctx) {
    const page = overviewPage();
    replace(root, page.head, page.body);
    const reader = throttled(() => refresh(ctx.api, page), REFRESH_MS);
    reader.soon();
    const unsubscribe = ctx.live.subscribe(reader.soon);
    const slide = setInterval(reader.soon, SLIDE_MS);
    return () => {
      page.stopped = true;
      reader.stop();
      unsubscribe();
      clearInterval(slide);
    };
  },
};
