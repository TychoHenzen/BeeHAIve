// Pure decisions behind the Triggers page's project groups and its Enable all
// and Disable all controls. No DOM here, so node --test covers every rule
// (tests/binding-groups.test.mjs).
import { folderName } from "../format.js";

// A folder as a grouping key, so C:\Repo\ and c:/repo name one project.
// ASSUMPTION: folders compare without case, as on Windows, the only place
// BeeHAIve schedules bindings.
export function folderKey(path) {
  if (typeof path !== "string") return "";
  const slashed = path.trim().replace(/[\\/]+/g, "/");
  return slashed.replace(/\/$/, "").toLowerCase();
}

// Each project's default folder as a key, mapped to the project's name. The
// first project to claim a folder names it.
function projectNames(projects) {
  const names = new Map();
  for (const project of projects ?? []) {
    const key = folderKey(project?.default_cwd);
    const named = typeof project?.name === "string";
    if (key && named && !names.has(key)) names.set(key, project.name);
  }
  return names;
}

// The group key of a binding: its folder, or "" for a file that is not a
// binding or names no folder.
function bindingKey(binding) {
  return binding.error ? "" : folderKey(binding.cwd);
}

function newGroup(key, binding, names) {
  if (!key) return { key, label: "No project", cwd: null, bindings: [] };
  const label = names.get(key) ?? folderName(binding.cwd.trim());
  return { key, label, cwd: binding.cwd, bindings: [] };
}

// Named groups by name, without case, and "No project" last.
function groupOrder(a, b) {
  const unnamed = Number(a.key === "") - Number(b.key === "");
  const byLabel = { sensitivity: "base" };
  return unnamed || a.label.localeCompare(b.label, undefined, byLabel);
}

// Bindings grouped by the folder they run in, each group named after the
// Archon project whose default folder that is, else after the folder itself.
// Files that are not bindings, or name no folder, come last as "No project".
export function groupBindings(bindings, projects) {
  const names = projectNames(projects);
  const groups = new Map();
  for (const binding of bindings ?? []) {
    const key = bindingKey(binding);
    if (!groups.has(key)) groups.set(key, newGroup(key, binding, names));
    groups.get(key).bindings.push(binding);
  }
  return [...groups.values()].sort(groupOrder);
}

// A binding's schedule as a switch: "on" while its Windows task fires, "off"
// while the task is disabled, "held" while a trigger pause has it off and
// Resume will turn it back on (the page marks such a task `held`), "none"
// with no task, "broken" for a file that is not a binding.
export function scheduleState(binding, task) {
  if (binding?.error) return "broken";
  if (!task) return "none";
  if (task.held) return "held";
  return task.state === "Disabled" ? "off" : "on";
}

// What turning a set of bindings on or off would touch. `resume` and `create`
// together are what Enable all does; `disable` is what Disable all does. A
// held task is already off, so disabling it only keeps it off after Resume.
export function switchPlan(bindings, taskFor) {
  const plan = { on: [], held: [], resume: [], create: [], disable: [] };
  const lists = {
    on: [plan.on, plan.disable],
    held: [plan.held, plan.disable],
    off: [plan.resume],
    none: [plan.create],
  };
  for (const binding of bindings) {
    const state = scheduleState(binding, taskFor(binding.name));
    for (const list of lists[state] ?? []) list.push(binding.name);
  }
  return plan;
}

// "4 of 6 on, 1 disabled, 1 not scheduled" for a group's header.
export function switchSummary(plan, total) {
  const parts = [`${plan.on.length} of ${total} on`];
  if (plan.held.length) parts.push(`${plan.held.length} paused`);
  if (plan.resume.length) parts.push(`${plan.resume.length} disabled`);
  if (plan.create.length) parts.push(`${plan.create.length} not scheduled`);
  return parts.join(", ");
}
