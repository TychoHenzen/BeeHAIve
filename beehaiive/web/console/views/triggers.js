// Trigger bindings and their schedules: the part of Archon its web UI leaves
// out. A binding file says which workflow `archon trigger fire` starts. Archon
// only installs schedules on macOS, so here each binding can get a Windows
// Task Scheduler task named Archon-<binding> that fires it on its interval.
// The parts of the page live beside model.js, each taking this page's state.
import { bindingCard } from "../binding-card.js";
import { workflowCache } from "../binding-workflow.js";
import { renderForm } from "../binding-form.js";
import { bindingGroups, renderGroups } from "../binding-groups-panel.js";
import { el, notice, replace, section } from "../dom.js";
import { loadHealth, loadReceipts } from "../trigger-receipts.js";
import { switchBindings } from "../trigger-stops.js";
import { restartPanel } from "./restart-panel.js";

const INTRO = [
  "A binding is a JSON file that tells archon trigger fire which workflow" +
    " to start, where and as whom. ",
  "On Windows a scheduled task named Archon-<binding> fires it on its" +
    " interval.",
];
const OTHER_HOME =
  "ARCHON_HOME is not the default. Scheduled tasks run archon with the" +
  " default home.";
const PAUSE_UNKNOWN =
  "BeeHAIve could not read whether triggers are paused, so enabling and" +
  " firing wait until it can.";

// saved: the binding a save just wrote, so its reloaded card can say so.
// fireSlots: each card's place for how its newest fire went, by binding name.
// stops: by binding name, what its last unschedule or failed delete did,
// kept until hidden so its live runs stay at hand.
// pause: the pause for a restart ({ paused, names, since }), or null while
// unknown. While paused nothing may be enabled, scheduled or fired.
// tasksRead: whether Task Scheduler has answered yet. Until it has, the
// bindings are listed without their tasks and nothing can be scheduled.
function newState() {
  return {
    directory: "",
    bindings: [],
    tasks: new Map(),
    scheduling: true,
    scheduleError: null,
    tasksRead: false,
    pause: null,
    identity: null,
    projects: [],
    defaultHome: true,
    saved: null,
    fireSlots: new Map(),
    stops: new Map(),
  };
}

// deletedSlot: what the last delete did, since its card is gone.
function newSlots() {
  const slot = () => el("div", {});
  return {
    healthNote: slot(),
    deletedSlot: slot(),
    bindingList: slot(),
    formSlot: slot(),
    receiptList: slot(),
  };
}

function layout(root, slots, restart) {
  replace(
    root,
    el(
      "div",
      { class: "page-head" },
      el("h1", {}, "Triggers and schedules"),
      el("p", { class: "muted" }, ...INTRO),
    ),
    section("Restart safely", restart.root),
    section("Bindings", slots.healthNote, slots.deletedSlot, slots.bindingList),
    section("New binding", slots.formSlot),
    section("Recent trigger receipts", slots.receiptList),
  );
}

// A Task Scheduler failure still lists the bindings, without their tasks.
const schedulesOf = (api) =>
  api.schedules().catch((error) => ({ supported: true, error }));

function keepListing(state, listing, pause) {
  state.directory = listing.directory;
  state.bindings = listing.bindings ?? [];
  state.defaultHome = listing.defaultHome !== false;
  state.pause = pause;
  state.fireSlots = new Map();
}

function keepTasks(state, schedules) {
  state.scheduling = schedules.supported !== false;
  state.scheduleError = schedules.error ?? null;
  const tasks = (schedules.tasks ?? []).map((task) => [task.name, task]);
  state.tasks = new Map(tasks);
  state.tasksRead = true;
}

function bindingsView(page) {
  const { state } = page;
  const error = state.scheduleError;
  return [
    error ? notice(`Task Scheduler: ${error.message}`, "error") : null,
    state.pause ? null : notice(PAUSE_UNKNOWN, "error"),
    state.defaultHome ? null : notice(OTHER_HOME, "error"),
    state.bindings.length
      ? renderGroups(page.groups, state.bindings, state.projects)
      : notice(`No bindings yet. They live in ${state.directory}.`),
  ];
}

// The restart panel reads the same tasks and pause as the bindings.
function showRestart(page, schedules) {
  const { message } = schedules.error ?? {};
  page.restart.show({
    tasks: schedules.error ? null : (schedules.tasks ?? []),
    tasksError: message ?? null,
    pause: page.state.pause,
  });
}

async function loadBindings(page) {
  const { api, state, slots } = page;
  try {
    const pause = api.pauseStatus().catch(() => null);
    const tasks = schedulesOf(api);
    const [listing, paused] = await Promise.all([api.bindings(), pause]);
    keepListing(state, listing, paused);
    // Task Scheduler takes seconds to answer, so the first load lists the
    // bindings before it does. A later reload keeps the tasks it has.
    if (!state.tasksRead) replace(slots.bindingList, ...bindingsView(page));
    const schedules = await tasks;
    keepTasks(state, schedules);
    showRestart(page, schedules);
    replace(slots.bindingList, ...bindingsView(page));
    if (state.bindings.length) loadHealth(page);
    // A pause, a resume or a Keep off changes what every page's banner says.
    page.refreshTriggers();
  } catch (error) {
    replace(slots.bindingList, notice(error.message, "error"));
  }
}

function start(page) {
  const { api, state } = page;
  // The bindings are grouped by project, so they wait for the projects. Only
  // the form needs the identity, which Archon takes over a second to give.
  const listed = api
    .projects()
    .catch(() => [])
    .then((projects) => {
      state.projects = Array.isArray(projects) ? projects : [];
      return page.reload();
    });
  const identity = api
    .identity()
    .catch(() => ({ identity: null }))
    .then((who) => {
      state.identity = who.identity;
    });
  Promise.all([listed, identity]).then(() => renderForm(page));
  loadReceipts(page);
}

// A task the pause turned off is held: Resume turns it back on.
function taskOf(state, name) {
  const task = state.tasks.get(`Archon-${name}`) ?? null;
  const { pause } = state;
  const held =
    task?.state === "Disabled" && pause?.paused && pause.names.includes(name);
  return held ? { ...task, held: true } : task;
}

// `page` is what every part of the page shares: the API client, the route's
// params, the state, the slots it draws into, and the binding groups.
function mount(root, params, ctx) {
  const page = { api: ctx.api, params, state: newState(), slots: newSlots() };
  const workflowsFor = workflowCache(ctx.api);
  page.reload = () => loadBindings(page);
  page.refreshTriggers = () => ctx.refreshTriggers();
  page.switchTo = (names, enabled) => switchBindings(page, names, enabled);
  page.taskFor = (name) => taskOf(page.state, name);
  // Unknown counts as paused, so nothing starts behind a pause the page
  // could not read.
  page.paused = () => page.state.pause?.paused !== false;
  // What the binding forms choose from, as the page last read it.
  page.fieldChoices = () => ({
    projects: page.state.projects,
    bindings: page.state.bindings,
    workflowsFor,
  });
  page.restart = restartPanel(ctx, { onChange: () => page.reload() });
  page.groups = bindingGroups({
    card: (binding) => bindingCard(page, binding),
    taskFor: page.taskFor,
    canSwitch: () =>
      page.state.tasksRead && page.state.scheduling && !page.state.scheduleError,
    canEnable: () => !page.paused(),
    switchTo: page.switchTo,
  });
  layout(root, page.slots, page.restart);
  start(page);
  return () => page.restart.stop();
}

export default {
  id: "triggers",
  title: "Triggers",
  nav: true,
  match: (path) => (path === "/triggers" ? {} : null),
  mount,
};
