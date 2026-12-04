// The side bar's pace monitor: a small card under the page links that says how
// the weekly pace gate holds Claude Code sessions now. pace-model.js decides
// what it says; this draws it and reads it again every half minute.
import { el, replace } from "./dom.js";
import { paceView } from "./pace-model.js";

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

function card(view) {
  const details = view.details.filter(([, text]) => text);
  return [
    el(
      "div",
      { class: "pace-head" },
      el("span", { class: "pace-title" }, "Pace gate"),
      el("span", { class: "pace-state", "data-tone": view.tone }, view.status),
    ),
    view.meter ? meter(view.meter, view.tone) : null,
    view.limits ? el("p", { class: "pace-line" }, view.limits) : null,
    el("p", { class: "pace-line pace-hold" }, view.hold),
    el("p", { class: "pace-line" }, view.slowdown),
    details.length
      ? el(
          "details",
          { class: "pace-more" },
          el("summary", {}, "Details"),
          el("dl", {}, details.map(([term, text]) => [el("dt", {}, term), el("dd", {}, text)])),
        )
      : null,
  ];
}

// Starts reading into `slot` and returns nothing: the card lives as long as
// the console. A failed read or a missing gate hides the card.
export function startPaceMonitor(slot, api) {
  let open = false;
  // The interval and a tab coming back can both start a read, and the older
  // one may answer last, so only the latest read draws the card.
  let latest = 0;
  async function refresh() {
    if (document.hidden) return;
    const read = ++latest;
    let view = null;
    try {
      view = paceView(await api.pace(), Date.now());
    } catch {
      view = null;
    }
    if (read !== latest) return;
    slot.hidden = view === null;
    if (view === null) return replace(slot);
    open = slot.querySelector("details.pace-more")?.open ?? open;
    replace(slot, card(view));
    const more = slot.querySelector("details.pace-more");
    if (more) more.open = open;
  }
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, POLL_MS);
  refresh();
}
