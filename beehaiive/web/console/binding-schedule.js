// A binding's Windows task, on its card on the Triggers page: whether it
// fires, when it fires next and last, and the buttons that create, switch or
// remove it.
import { actionButton, ago, el } from "./dom.js";
import { formatInterval } from "./trigger-model.js";
import { unschedule } from "./trigger-stops.js";

const FIRING = new Set(["Ready", "Running"]);
const RUNS_KEEP_GOING =
  " Runs it already started keep going, and the page lists them so you can" +
  " cancel them.";

const disableQuestion = (name) =>
  `Disable the Windows task Archon-${name} and withdraw the starts Archon` +
  " still has queued for it? The task keeps its interval and fires again" +
  " once you enable it, but withdrawn starts do not come back." +
  RUNS_KEEP_GOING;

const unscheduleQuestion = (name) =>
  `Delete the Windows task Archon-${name} and withdraw the starts Archon` +
  " still has queued for it? The binding file stays." +
  RUNS_KEEP_GOING;

async function install(page, name) {
  await page.api.installSchedule(name);
  // Its last stop report no longer holds: the task fires again.
  page.state.stops.delete(name);
  await page.reload();
}

function installButton(page, binding) {
  const schedule = () => install(page, binding.name);
  const every = formatInterval(binding.intervalSeconds);
  return actionButton("Schedule it", schedule, {
    confirm:
      `Create the Windows task Archon-${binding.name}? It fires this` +
      ` binding ${every} while you are signed in.`,
    tone: "primary",
  });
}

function nextRun(task) {
  if (!task.nextRun) return null;
  const when = new Date(task.nextRun).toLocaleTimeString();
  return el("span", { class: "small" }, " next ", when);
}

function lastRun(task) {
  if (!task.lastRun) return null;
  const when = [" last ", ago(task.lastRun), ` (result ${task.lastResult})`];
  return el("span", { class: "small muted" }, ...when);
}

function switchButton(page, binding, task) {
  const disabled = task.state === "Disabled";
  const turn = () => page.switchTo([binding.name], disabled);
  if (disabled) return actionButton("Enable", turn, { tone: "primary" });
  const confirm = disableQuestion(binding.name);
  return actionButton("Disable", turn, { confirm });
}

export function scheduleCell(page, binding) {
  if (!page.state.scheduling) {
    return el("span", { class: "muted small" }, "Scheduling needs Windows.");
  }
  const task = page.taskFor(binding.name);
  if (!task) return installButton(page, binding);
  const tone = FIRING.has(task.state) ? "running" : "paused";
  const remove = () => unschedule(page, binding.name);
  const confirm = unscheduleQuestion(binding.name);
  return el(
    "div",
    { class: "schedule" },
    el("span", { class: `pill tone-${tone}` }, task.state),
    nextRun(task),
    lastRun(task),
    switchButton(page, binding, task),
    actionButton("Unschedule", remove, { confirm }),
  );
}
