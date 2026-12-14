// A binding's Windows task, on its card on the Triggers page: whether it
// fires, when it fires next and last, and the buttons that create, switch or
// remove it. While triggers are paused for a restart nothing here turns a
// task on.
import { actionButton, ago, el } from "./dom.js";
import { formatInterval } from "./trigger-model.js";
import { unschedule } from "./trigger-stops.js";

const FIRING = new Set(["Ready", "Running"]);
const RUNS_KEEP_GOING =
  " Runs it already started keep going, and the page lists them so you can" +
  " cancel them.";
const PAUSED_TITLE = "Triggers are paused for a restart. Resume them first.";

const disableQuestion = (name) =>
  `Disable the Windows task Archon-${name} and withdraw the starts Archon` +
  " still has queued for it? The task keeps its interval and fires again" +
  " once you enable it, but withdrawn starts do not come back." +
  RUNS_KEEP_GOING;

const keepOffQuestion = (name) =>
  `Keep ${name} off when the triggers resume, and withdraw the starts Archon` +
  " still has queued for it? Its Windows task stays, disabled, until you" +
  " enable it." +
  RUNS_KEEP_GOING;

const unscheduleQuestion = (name) =>
  `Delete the Windows task Archon-${name} and withdraw the starts Archon` +
  " still has queued for it? The binding file stays." +
  RUNS_KEEP_GOING;

// A button that would start something, greyed out while triggers are paused.
export const pausedButton = (text) =>
  el("button", { type: "button", disabled: true, title: PAUSED_TITLE }, text);

async function install(page, name) {
  await page.api.installSchedule(name);
  // Its last stop report no longer holds: the task fires again.
  page.state.stops.delete(name);
  await page.reload();
}

function installButton(page, binding) {
  if (page.paused()) {
    const wait = "Resume the triggers to schedule it.";
    return el("span", { class: "muted small" }, wait);
  }
  const schedule = () => install(page, binding.name);
  const every = formatInterval(binding.intervalSeconds);
  return actionButton("Schedule it", schedule, {
    confirm:
      `Create the Windows task Archon-${binding.name}? It fires this` +
      ` binding ${every} while you are signed in.`,
    tone: "primary",
  });
}

// A disabled task has a next run time, but it does not fire then.
function nextRun(task) {
  if (!task.nextRun || task.state === "Disabled") return null;
  const when = new Date(task.nextRun).toLocaleTimeString();
  return el("span", { class: "small" }, " next ", when);
}

function lastRun(task) {
  if (!task.lastRun) return null;
  const when = [" last ", ago(task.lastRun), ` (result ${task.lastResult})`];
  return el("span", { class: "small muted" }, ...when);
}

// A task the pause turned off is held: Resume turns it back on, unless the
// person keeps it off.
function statePill(task) {
  const tone = FIRING.has(task.state) ? "running" : "paused";
  const title = task.held ? "Resume turns it back on." : null;
  const text = task.held ? "Paused" : task.state;
  return el("span", { class: `pill tone-${tone}`, title }, text);
}

function switchButton(page, binding, task) {
  const turn = (enabled) => () => page.switchTo([binding.name], enabled);
  if (task.held) {
    const confirm = keepOffQuestion(binding.name);
    return actionButton("Keep off", turn(false), { confirm });
  }
  if (task.state !== "Disabled") {
    const confirm = disableQuestion(binding.name);
    return actionButton("Disable", turn(false), { confirm });
  }
  if (page.paused()) return pausedButton("Enable");
  return actionButton("Enable", turn(true), { tone: "primary" });
}

export function scheduleCell(page, binding) {
  if (!page.state.tasksRead) {
    return el("span", { class: "muted small" }, "Reading its scheduled task...");
  }
  if (!page.state.scheduling) {
    return el("span", { class: "muted small" }, "Scheduling needs Windows.");
  }
  const task = page.taskFor(binding.name);
  if (!task) return installButton(page, binding);
  const remove = () => unschedule(page, binding.name);
  const confirm = unscheduleQuestion(binding.name);
  return el(
    "div",
    { class: "schedule" },
    statePill(task),
    nextRun(task),
    lastRun(task),
    switchButton(page, binding, task),
    actionButton("Unschedule", remove, { confirm }),
  );
}
