// Pure decisions the Restart safely panel makes about trigger tasks and
// live runs. No DOM here, so node --test covers every rule
// (tests/console-restart-model.test.mjs).

import { isLive, secondsBetween } from "./model.js";

// Where a restart stands with the Windows tasks that fire bindings. Two
// separate questions: `paused` is whether a pause is waiting for Resume, from
// BeeHAIve's pause record (GET /api/archon/triggers/pause) alone, with `held`
// the tasks Resume turns back on; `firing` counts the tasks that are on and
// can start a run. A binding disabled on its own is neither.
export function pauseState(pause, tasks) {
  const list = tasks ?? [];
  const firing = list.filter((task) => task?.state !== "Disabled").length;
  const held = pause?.paused ? (pause.names ?? []).length : 0;
  return { paused: pause?.paused === true, held, firing, total: list.length };
}

// A fire's run is claimed by its own archon process within seconds, so a run
// still pending with no process after this long was never going to start.
const UNCLAIMED_AFTER_SECONDS = 600;

// What each live run means for a restart. Archon names the process that
// executes a run in metadata.execution_owner ({ host, pid }).
//   running: its process is alive, so a restart would cut it off.
//   starting: pending, and its process may still claim it.
//   waiting: paused on a person's answer, which Archon's server picks up, so
//     a restart keeps it.
//   interrupted: its process is gone. It still holds its binding's resource,
//     so every later fire of that binding is skipped until it ends.
// `processes` is what /api/archon/triggers/processes said.
export function restartRuns(runs, processes, nowMs) {
  return (runs ?? [])
    .filter((run) => isLive(run))
    .map((run) => ({
      run,
      binding: run.metadata?.resource_start?.bindingId ?? null,
      state: restartState(run, processes, nowMs),
    }));
}

function restartState(run, processes, nowMs) {
  // ASSUMPTION: a paused run holds no process; its answer resumes it through
  // Archon's server. No paused run existed to confirm this on 2026-11-25.
  if (run.status === "paused") return "waiting";
  const owner = run.metadata?.execution_owner;
  if (owner && processes?.supported && owner.host === processes.host && Number.isInteger(owner.pid)) {
    return processes.pids.includes(owner.pid) ? "running" : "interrupted";
  }
  if (run.status === "pending" && !owner) {
    const age = secondsBetween(run.started_at, null, nowMs);
    return age !== null && age > UNCLAIMED_AFTER_SECONDS ? "interrupted" : "starting";
  }
  // A process on another host, or one this console cannot list, is taken to be alive.
  return "running";
}

// Whether a restart is safe now: "busy" while a run is going, "unpaused" when
// none is but a task can start one, "safe" when neither. `pause` is what
// pauseState gave.
export function restartVerdict(pause, entries) {
  const busy = entries.filter((entry) => entry.state === "running" || entry.state === "starting").length;
  if (busy > 0) return { verdict: "busy", busy };
  return { verdict: pause.firing > 0 ? "unpaused" : "safe", busy };
}
