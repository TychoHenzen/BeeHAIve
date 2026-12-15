// The console shell: a hash router over a registry of pages.
//
// To add a page, write a module in views/ that exports
//   { id, title, nav, match(path) -> params | null, mount(root, params, ctx) -> cleanup }
// and list it in VIEWS. A page with nav: true also needs an icon in
// web/theme.css and a link in web/sessions.html. mount gets ctx = { api, live, navigate, refreshAttention,
// refreshTriggers } and returns a function that undoes whatever it started
// (timers, live listeners).
import { api, liveFeed } from "./api.js";
import { el, link, replace } from "./dom.js";
import { startPaceMonitor } from "./pace-panel.js";
import { remember, remembered } from "./prefs.js";
import { LIVE_REFRESH_MS, throttled } from "./throttle.js";
import attention from "./views/attention.js";
import burnup from "./views/burnup.js";
import config from "./views/config.js";
import launch from "./views/launch.js";
import overview from "./views/overview.js";
import pipeline from "./views/pipeline.js";
import projects from "./views/projects.js";
import run from "./views/run.js";
import runs from "./views/runs.js";
import session from "./views/session.js";
import triggers from "./views/triggers.js";
import workflows from "./views/workflows.js";

const VIEWS = [overview, runs, attention, pipeline, burnup, workflows, launch, projects, triggers, config, run, session];
// Pages with no side bar link of their own light up the one they belong to.
const NAV_PARENT = { run: "runs", session: "runs" };
// ASSUMPTION: the Overview answers "what happened today" for every project at
// once, so it is the page BeeHAIve opens on; the Runs page is one click away.
const HOME = "/overview";

const root = document.getElementById("view");
const nav = document.getElementById("nav");
const liveState = document.getElementById("live-state");
const archonLink = document.getElementById("archon-link");
const pausedBanner = document.getElementById("paused-banner");
// The pause is a small file BeeHAIve keeps, cheap to read. It changes through
// a Triggers page, which refreshes at once, or in another tab or checkout.
const TRIGGER_POLL_MS = 30000;

const LIVE_TEXT = { live: "Live", reconnecting: "Reconnecting...", offline: "Archon offline" };
const live = liveFeed((state) => {
  liveState.textContent = LIVE_TEXT[state] ?? state;
  liveState.dataset.state = state;
});

// The side bar names each page by its view id, which also picks its icon in
// web/theme.css. The sessions page writes the same links in its own markup.
const navLinks = new Map();
const attentionCount = el("span", { class: "count", hidden: true });
for (const view of VIEWS.filter((v) => v.nav)) {
  const link = el(
    "a",
    { href: `#/${view.id}`, "data-icon": view.id },
    view.title,
    view.id === "attention" ? attentionCount : null,
  );
  navLinks.set(view.id, link);
  nav.append(link);
}
nav.append(
  el("span", { class: "nav-divider", role: "presentation" }),
  el("a", { href: "/sessions", "data-icon": "sessions" }, "Sessions"),
);

async function readAttention() {
  try {
    const queue = await api.attention();
    const count = (queue.items ?? []).length;
    attentionCount.textContent = String(count);
    attentionCount.hidden = count === 0;
  } catch {
    attentionCount.hidden = true;
  }
}

// The count is read again on live events, on a timer and after an answer.
// All three go through one gate, so they never ask Archon twice at once.
const attentionReader = throttled(readAttention, LIVE_REFRESH_MS);
const refreshAttention = attentionReader.soon;

// Triggers paused for a restart stay paused until someone resumes them, also
// across the restart, so every page says so. Only a pause shows: a binding
// disabled on its own is no pause.
async function refreshTriggers() {
  let pause = null;
  try {
    pause = await api.pauseStatus();
  } catch {
    pause = null;
  }
  const paused = pause?.paused === true;
  pausedBanner.hidden = !paused;
  if (!paused) return replace(pausedBanner);
  const held = pause.names?.length ?? 0;
  const tasks = held === 1 ? "1 trigger task stays" : `${held} trigger tasks stay`;
  const what = held
    ? `Triggers are paused for a restart: ${tasks} off until you resume them.`
    : "Triggers are paused for a restart: nothing is enabled or fired until you resume them.";
  replace(pausedBanner, `${what} `, link("/triggers", "Resume on the Triggers page"));
}

function parseHash() {
  const raw = location.hash.replace(/^#/, "") || HOME;
  const at = raw.indexOf("?");
  const path = at === -1 ? raw : raw.slice(0, at);
  const query = Object.fromEntries(new URLSearchParams(at === -1 ? "" : raw.slice(at + 1)));
  return { path, query };
}

function navigate(path) {
  location.hash = `#${path}`;
}

const ctx = { api, live, navigate, refreshAttention, refreshTriggers };
let cleanup = () => {};

function route() {
  const { path, query } = parseHash();
  let view = null;
  let params = null;
  for (const candidate of VIEWS) {
    params = candidate.match(path);
    if (params) {
      view = candidate;
      break;
    }
  }
  if (!view) {
    navigate(HOME);
    return;
  }
  cleanup();
  for (const [id, link] of navLinks) {
    if (id === (NAV_PARENT[view.id] ?? view.id)) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = `${view.title} - BeeHAIve`;
  replace(root);
  root.scrollTop = 0;
  cleanup = view.mount(root, { ...query, ...params }, ctx) ?? (() => {});
}

window.addEventListener("hashchange", route);
live.subscribe(refreshAttention);
setInterval(refreshAttention, 30000);
api
  .settings()
  .then((settings) => {
    if (settings?.url) archonLink.href = `${settings.url}/console`;
  })
  .catch(() => {});
setInterval(refreshTriggers, TRIGGER_POLL_MS);
// The side bar folds away so a wide page, such as a workflow's map, gets the
// whole window. A small button in the corner brings it back.
const sideShow = document.getElementById("side-show");
function foldSide(hidden) {
  document.body.classList.toggle("side-hidden", hidden);
  sideShow.hidden = !hidden;
  remember("side-hidden", hidden);
}
document.getElementById("side-hide").addEventListener("click", () => foldSide(true));
sideShow.addEventListener("click", () => foldSide(false));
foldSide(remembered("side-hidden"));
refreshAttention();
refreshTriggers();
startPaceMonitor(document.getElementById("pace"), api);
route();
