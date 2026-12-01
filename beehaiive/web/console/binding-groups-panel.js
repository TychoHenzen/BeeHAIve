// The Triggers page's bindings, grouped by the project they run in. Each
// group folds away and carries Enable all and Disable all; with more than one
// group, a row above them switches every project at once.
import { actionButton, el } from "./dom.js";
import {
  folderKey,
  groupBindings,
  switchPlan,
  switchSummary,
} from "./binding-groups.js";

const bindingCount = (n) => (n === 1 ? "1 binding" : `${n} bindings`);

function enableQuestion(plan, where) {
  const { resume, create } = plan;
  const total = bindingCount(resume.length + create.length);
  const parts = [`Enable ${total} in ${where}?`];
  if (resume.length) {
    const tasks = resume.length === 1 ? "task resumes" : "tasks resume";
    parts.push(`${resume.length} disabled ${tasks}.`);
  }
  if (create.length) {
    const gets = create.length === 1 ? "gets" : "get";
    parts.push(
      `${create.length} without a task ${gets} a new Windows task, started` +
        " a minute apart, that fires while you are signed in.",
    );
  }
  return parts.join(" ");
}

function disableQuestion(plan, where) {
  const held = plan.held.length
    ? ` ${plan.held.length} of them are paused now and stay off after Resume.`
    : "";
  return (
    `Disable ${bindingCount(plan.disable.length)} in ${where}? Their Windows` +
    " tasks stay, with their intervals, but do not fire until you enable them." +
    " The starts Archon still has queued for them are withdrawn, and those do" +
    " not come back. Runs they already started keep going." +
    held
  );
}

// Each button stays visible but greyed out when it has nothing to change,
// and Enable all also while triggers are paused.
function bulkButtons(view, bindings, where) {
  if (!view.canSwitch()) return null;
  const plan = switchPlan(bindings, view.taskFor);
  const turnOn = [...plan.resume, ...plan.create];
  const enable = actionButton("Enable all", () => view.switchTo(turnOn, true), {
    confirm: enableQuestion(plan, where),
  });
  const disable = actionButton(
    "Disable all",
    () => view.switchTo(plan.disable, false),
    { confirm: disableQuestion(plan, where) },
  );
  enable.disabled = turnOn.length === 0 || !view.canEnable();
  if (!view.canEnable()) {
    enable.title = "Triggers are paused for a restart. Resume them first.";
  }
  disable.disabled = plan.disable.length === 0;
  return el("div", { class: "bulk" }, enable, disable);
}

function summary(view, bindings) {
  if (!view.canSwitch()) return bindingCount(bindings.length);
  return switchSummary(switchPlan(bindings, view.taskFor), bindings.length);
}

function foldButton(view, group, body) {
  const expanded = String(!body.hidden);
  const toggle = el(
    "button",
    { type: "button", class: "group-toggle", "aria-expanded": expanded },
    group.label,
  );
  toggle.addEventListener("click", () => {
    body.hidden = !body.hidden;
    toggle.setAttribute("aria-expanded", String(!body.hidden));
    if (body.hidden) view.open.delete(group.key);
    else view.open.add(group.key);
  });
  return toggle;
}

function groupPanel(view, group) {
  const hidden = !view.open.has(group.key);
  const cards = group.bindings.map(view.card);
  const body = el("div", { class: "group-body", hidden }, cards);
  const head = el(
    "div",
    { class: "group-head" },
    foldButton(view, group, body),
    el("span", { class: "muted small" }, summary(view, group.bindings)),
    bulkButtons(view, group.bindings, group.label),
  );
  const folder = group.cwd
    ? el("code", { class: "group-folder small" }, group.cwd)
    : null;
  return el("div", { class: "panel binding-group" }, head, folder, body);
}

function allProjects(view, bindings) {
  return el(
    "div",
    { class: "group-head all-groups" },
    el("strong", {}, "All projects"),
    el("span", { class: "muted small" }, summary(view, bindings)),
    bulkButtons(view, bindings, "all projects"),
  );
}

// `card` draws one binding, `taskFor` finds its Windows task, `canSwitch`
// says whether Task Scheduler can be asked, `canEnable` whether anything may
// be switched on (not while triggers are paused), and `switchTo` turns the
// named bindings on or off. `open` holds the keys of the groups shown
// expanded, so a re-render keeps them.
export function bindingGroups({ card, taskFor, canSwitch, canEnable, switchTo }) {
  const view = { card, taskFor, canSwitch, canEnable, switchTo };
  return { ...view, open: new Set(), drawn: false };
}

// Open the group of this folder on the next render, as after a save that put
// a binding there.
export function revealGroup(view, cwd) {
  view.open.add(folderKey(cwd));
}

// The groups, with the All projects row above them when there are several.
// A single project opens on the first render.
export function renderGroups(view, bindings, projects) {
  const groups = groupBindings(bindings, projects);
  if (!view.drawn && groups.length === 1) view.open.add(groups[0].key);
  view.drawn = true;
  const everything = groups.length > 1 ? allProjects(view, bindings) : null;
  return [everything, groups.map((group) => groupPanel(view, group))];
}
