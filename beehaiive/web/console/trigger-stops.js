// What stopping a binding did, on the Triggers page. Unschedule, Disable and
// Delete withdraw the starts Archon still has queued for the binding, and the
// report stays on its card with the runs it left going.
import { revealGroup } from "./binding-groups-panel.js";
import { actionButton, ago, el, link, notice, replace, short } from "./dom.js";
import { liveRunNote, quietStop, stopLines } from "./trigger-model.js";

const STILL_LIVE =
  "Still live. Archon keeps these going until they end or you cancel them:";
const NOT_DELETED =
  "Not deleted. The binding file stays, so Delete can try again.";

function runState(run) {
  if (run.cancelled) return el("span", { class: "muted small" }, "Cancelled.");
  return el("span", { class: "small" }, liveRunNote(run));
}

const startedAt = (when) =>
  el("span", { class: "muted small" }, "started ", ago(when));

function cancelButton(run, api, draw) {
  const cancel = async () => {
    await api.cancel(run.id);
    run.cancelled = true;
    draw();
  };
  const what = `${run.workflow ?? "this"} run ${short(run.id)}`;
  return actionButton("Cancel run", cancel, {
    confirm: `Cancel ${what}? It stops where it is.`,
    tone: "danger",
  });
}

// A run the stopped binding started. Cancelling marks the run itself, so
// the kept report shows it cancelled when the bindings redraw.
function liveRun(run, api) {
  const row = el("li", {});
  const draw = () =>
    replace(
      row,
      link(`/runs/${run.id}`, el("code", {}, short(run.id))),
      run.workflow ? el("span", {}, run.workflow) : null,
      runState(run),
      run.startedAt ? startedAt(run.startedAt) : null,
      run.cancelled ? null : cancelButton(run, api, draw),
    );
  draw();
  return row;
}

function liveList(stop, api) {
  const live = Array.isArray(stop?.live) ? stop.live : [];
  if (!live.length) return null;
  return [
    el("p", { class: "notice" }, STILL_LIVE),
    el("ul", { class: "live-runs" }, live.map((run) => liveRun(run, api))),
  ];
}

const retryButton = (retry) =>
  actionButton("Try again", retry, { tone: "primary" });

// report: { heading, tone, stop, retry }. Lists what was withdrawn, what
// could not be, and the runs the binding started that are still live.
function stopReport(report, hide, api) {
  const { stop } = report;
  const again = report.retry && !stop?.stopped;
  return el(
    "div",
    { class: "stop-report" },
    notice(report.heading, report.tone),
    stopLines(stop).map((line) => notice(line.text, line.tone)),
    liveList(stop, api),
    el(
      "div",
      { class: "row" },
      again ? retryButton(report.retry) : null,
      el("button", { type: "button", onclick: hide }, "Hide"),
    ),
  );
}

export function cardReport(page, binding) {
  const { stops } = page.state;
  const report = stops.get(binding.name);
  if (!report) return null;
  const hide = () => {
    stops.delete(binding.name);
    node.remove();
  };
  const node = stopReport(report, hide, page.api);
  return node;
}

// Removing the task stops new fires; the server then withdraws the
// starts Archon still holds for the binding. Running it again is safe.
export async function unschedule(page, name) {
  const { removed, stop } = await page.api.removeSchedule(name);
  const heading = removed
    ? `Its Windows task Archon-${name} is gone.`
    : "It has no Windows task any more.";
  const retry = () => unschedule(page, name);
  page.state.stops.set(name, { heading, tone: "ok", stop, retry });
  await page.reload();
}

// The server keeps the file when a queued start could not be withdrawn,
// so the binding's card stays to say why and Delete can be tried again.
export async function deleteBinding(page, name) {
  const { state, slots } = page;
  try {
    const { stop } = await page.api.deleteBinding(name);
    state.stops.delete(name);
    const report = { heading: `Deleted ${name}.`, tone: "ok", stop };
    const hide = () => replace(slots.deletedSlot);
    replace(slots.deletedSlot, stopReport(report, hide, page.api));
  } catch (error) {
    if (!error.data?.stop) throw error;
    const { stop } = error.data;
    const heading = NOT_DELETED;
    state.stops.set(name, { heading, tone: "error", stop, retry: null });
  }
  await page.reload();
}

function switchedOff(result) {
  if (result.state === "Absent") return "It has no Windows task.";
  return `Its Windows task Archon-${result.name} is disabled.`;
}

function revealBinding(page, name) {
  const binding = page.state.bindings.find((each) => each.name === name);
  if (binding) revealGroup(page.groups, binding.cwd);
}

// A single binding's report always shows. Disable all keeps only the
// reports that say something, and opens their groups.
function keepStop(page, result, single) {
  if (!result.stop || (!single && quietStop(result.stop))) return;
  const retry = () => page.switchTo([result.name], false);
  const report = { heading: switchedOff(result), tone: "ok", retry };
  page.state.stops.set(result.name, { ...report, stop: result.stop });
  if (!single) revealBinding(page, result.name);
}

// Disabling withdraws the starts Archon still has queued for each binding
// it switched off. Enabling drops a kept report, since its task is back on.
function keepSwitches(page, results, enabled) {
  const single = results.length === 1;
  for (const result of results) {
    if (enabled && !result.error) page.state.stops.delete(result.name);
    keepStop(page, result, single);
  }
}

// Turn the named bindings' tasks on or off in one request. The list reloads
// even when the request fails, since an earlier batch may have switched
// already. The reports are kept first, so the reloaded cards can show them.
// The alert names each binding that did not switch.
export async function switchBindings(page, names, enabled) {
  let results = [];
  try {
    ({ results } = await page.api.switchSchedules(names, enabled));
    keepSwitches(page, results ?? [], enabled);
  } finally {
    await page.reload();
  }
  const failed = (results ?? []).filter((result) => result.error);
  if (!failed.length) return;
  const lines = failed.map((result) => `${result.name}: ${result.error}`);
  throw new Error(lines.join("\n"));
}
