// Draw the installed pace gates under the page links and refresh every half minute.
import { el, replace } from "./dom.js";
import { paceViews } from "./pace-model.js";

// The hook's usage feed changes about once a minute, so a half-minute read
// keeps the card current without running the hook more than it needs.
const POLL_MS = 30000;

// The usage bar: the fill is weekly usage, one tick marks even pace and one the
// cap. The printed limits line below it carries the same numbers as text.
function meter({ used, even, cap }, tone) {
  const at = (value) => `${Math.min(100, Math.max(0, value))}%`;
  const label = `Weekly usage ${used}%, even pace ${even}%, cap ${cap}%`;
  return el(
    "div",
    { class: "pace-meter", "data-tone": tone, role: "img", "aria-label": label, title: label },
    el("span", { class: "pace-fill", style: `width: ${at(used)}` }),
    el("span", { class: "pace-tick even", style: `left: ${at(even)}` }),
    el("span", { class: "pace-tick cap", style: `left: ${at(cap)}` }),
  );
}

function card(view, open) {
  const details = view.details.filter(([, text]) => text);
  const more = details.length
    ? el(
        "details",
        { class: "pace-more" },
        el("summary", {}, "Details"),
        el("dl", {}, details.map(([term, text]) => [el("dt", {}, term), el("dd", {}, text)])),
      )
    : null;
  if (more) more.open = open;
  return el(
    "section",
    { class: "pace", "data-provider": view.id, "aria-label": `${view.name} pace gate` },
    el(
      "div",
      { class: "pace-head" },
      el("span", { class: "pace-title" }, view.name),
      el("span", { class: "pace-state", "data-tone": view.tone }, view.status),
    ),
    view.meter ? meter(view.meter, view.tone) : null,
    view.limits ? el("p", { class: "pace-line" }, view.limits) : null,
    el("p", { class: "pace-line pace-hold" }, view.hold),
    view.slowdown ? el("p", { class: "pace-line" }, view.slowdown) : null,
    more,
  );
}

export function startPaceMonitor(slot, api) {
  const open = new Map();
  // The interval and a tab coming back can both start a read, and the older
  // one may answer last, so only the latest read draws the card.
  let latest = 0;
  async function refresh() {
    if (document.hidden) return;
    const read = ++latest;
    let views;
    try {
      views = paceViews(await api.pace(), Date.now());
    } catch {
      views = [];
    }
    if (read !== latest) return;
    for (const section of slot.children) {
      const more = section.querySelector("details.pace-more");
      if (more) open.set(section.dataset.provider, more.open);
    }
    slot.hidden = views.length === 0;
    replace(slot, views.map((view) => card(view, open.get(view.id) ?? false)));
  }
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, POLL_MS);
  refresh();
}
