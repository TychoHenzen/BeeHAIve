// Trigger bindings and their schedules: the part of Archon its web UI leaves
// out. A binding file says which workflow `archon trigger fire` starts. Archon
// only installs schedules on macOS, so here each binding can get a Windows
// Task Scheduler task named Archon-<binding> that fires it on its interval.
// The parts of the page live beside model.js, each taking this page's state.
import { bindingCard } from "../binding-card.js";
import { renderForm } from "../binding-form.js";
import { bindingGroups, renderGroups } from "../binding-groups-panel.js";
import { el, notice, replace, section } from "../dom.js";
import { loadHealth, loadReceipts } from "../trigger-receipts.js";
import { switchBindings } from "../trigger-stops.js";

const INTRO = [
  "A binding is a JSON file that tells archon trigger fire which workflow" +
    " to start, where and as whom. ",
  "On Windows a scheduled task named Archon-<binding> fires it on its" +
    " interval.",
];
const OTHER_HOME =
  "ARCHON_HOME is not the default. Scheduled tasks run archon with the" +
  " default home.";

// saved: the binding a save just wrote, so its reloaded card can say so.
// fireSlots: each card's place for how its newest fire went, by binding name.
// stops: by binding name, what its last unschedule or failed delete did,
// kept until hidden so its live runs stay at hand.
function newState() {
  return {
    directory: "",
    bindings: [],
    tasks: new Map(),
    scheduling: true,
    scheduleError: null,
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

function layout(root, slots) {
  replace(
    root,
    el(
      "div",
      { class: "page-head" },
      el("h1", {}, "Triggers and schedules"),
      el("p", { class: "muted" }, ...INTRO),
    ),
    section("Bindings", slots.healthNote, slots.deletedSlot, slots.bindingList),
    section("New binding", slots.formSlot),
    section("Recent trigger receipts", slots.receiptList),
  );
}

// A Task Scheduler failure still lists the bindings, without their tasks.
const schedulesOf = (api) =>
  api.schedules().catch((error) => ({ supported: true, error }));

function keepListing(state, listing, schedules) {
  state.directory = listing.directory;
  state.bindings = listing.bindings ?? [];
  state.defaultHome = listing.defaultHome !== false;
  state.scheduling = schedules.supported !== false;
  state.scheduleError = schedules.error ?? null;
  const tasks = (schedules.tasks ?? []).map((task) => [task.name, task]);
  state.tasks = new Map(tasks);
  state.fireSlots = new Map();
}

function bindingsView(page) {
  const { state } = page;
  const error = state.scheduleError;
  return [
    error ? notice(`Task Scheduler: ${error.message}`, "error") : null,
    state.defaultHome ? null : notice(OTHER_HOME, "error"),
    state.bindings.length
      ? renderGroups(page.groups, state.bindings, state.projects)
      : notice(`No bindings yet. They live in ${state.directory}.`),
  ];
}

async function loadBindings(page) {
  const { api, state, slots } = page;
  try {
    const asked = [api.bindings(), schedulesOf(api)];
    const [listing, schedules] = await Promise.all(asked);
    keepListing(state, listing, schedules);
    replace(slots.bindingList, ...bindingsView(page));
    if (state.bindings.length) loadHealth(page);
  } catch (error) {
    replace(slots.bindingList, notice(error.message, "error"));
  }
}

function start(page) {
  const { api, state } = page;
  const projects = api.projects().catch(() => []);
  const identity = api.identity().catch(() => ({ identity: null }));
  Promise.all([projects, identity]).then(([listed, who]) => {
    state.projects = Array.isArray(listed) ? listed : [];
    state.identity = who.identity;
    page.reload().then(() => renderForm(page));
  });
  loadReceipts(page);
}

// `page` is what every part of the page shares: the API client, the route's
// params, the state, the slots it draws into, and the binding groups.
function mount(root, params, ctx) {
  const page = { api: ctx.api, params, state: newState(), slots: newSlots() };
  page.reload = () => loadBindings(page);
  page.switchTo = (names, enabled) => switchBindings(page, names, enabled);
  page.taskFor = (name) => page.state.tasks.get(`Archon-${name}`) ?? null;
  page.groups = bindingGroups({
    card: (binding) => bindingCard(page, binding),
    taskFor: page.taskFor,
    canSwitch: () => page.state.scheduling && !page.state.scheduleError,
    switchTo: page.switchTo,
  });
  layout(root, page.slots);
  start(page);
  return () => {};
}

export default {
  id: "triggers",
  title: "Triggers",
  nav: true,
  match: (path) => (path === "/triggers" ? {} : null),
  mount,
};
