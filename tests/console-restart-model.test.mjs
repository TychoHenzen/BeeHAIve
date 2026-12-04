import assert from "node:assert/strict";
import { test } from "node:test";

import { pauseState, restartRuns, restartVerdict } from "../beehaiive/web/console/restart-model.js";

test("pause state takes paused from the record and firing from the tasks", () => {
  const record = { paused: true, names: ["a", "b"], since: "2026-11-30T10:00:00Z" };
  const tasks = [{ state: "Disabled" }, { state: "Disabled" }, { state: "Ready" }];
  assert.deepEqual(pauseState(record, tasks), { paused: true, held: 2, firing: 1, total: 3 });
  assert.deepEqual(pauseState(null, null), { paused: false, held: 0, firing: 0, total: 0 });
  // Every binding disabled on its own, with no record, is not a pause.
  const notPaused = { paused: false, names: [], since: null };
  const allOff = pauseState(notPaused, [{ state: "Disabled" }, { state: "Disabled" }]);
  assert.deepEqual(allOff, { paused: false, held: 0, firing: 0, total: 2 });
});

const NOW = Date.parse("2026-11-25T13:00:00Z");
const HOST = { supported: true, host: "BW_Laptop", pids: [47492] };
const liveRun = (id, status, owner, started = "2026-11-25T12:58:00Z") => ({
  id,
  status,
  started_at: started,
  metadata: { resource_start: { bindingId: `${id}-binding` }, ...(owner ? { execution_owner: owner } : {}) },
});

test("a run whose archon process is alive is running, and one whose process is gone was interrupted", () => {
  const entries = restartRuns(
    [
      liveRun("alive", "running", { host: "BW_Laptop", pid: 47492 }),
      liveRun("dead", "running", { host: "BW_Laptop", pid: 1 }),
      liveRun("done", "completed", { host: "BW_Laptop", pid: 1 }),
    ],
    HOST,
    NOW,
  );
  assert.deepEqual(
    entries.map((entry) => [entry.run.id, entry.binding, entry.state]),
    [
      ["alive", "alive-binding", "running"],
      ["dead", "dead-binding", "interrupted"],
    ],
  );
});

test("a pending run nobody claimed is starting at first and interrupted after ten minutes", () => {
  const entries = restartRuns(
    [
      liveRun("young", "pending", null, "2026-11-25T12:55:00Z"),
      liveRun("stale", "pending", null, "2026-11-24 06:58:37"),
    ],
    HOST,
    NOW,
  );
  assert.deepEqual(entries.map((entry) => entry.state), ["starting", "interrupted"]);
});

// Ten minutes is 600 seconds before NOW (13:00:00). Archon writes either
// form of a start time, and the cut must fall at the same second in both.
const UNCLAIMED_AGES = [
  ["12:50:01", "starting"], // 599 seconds old
  ["12:50:00", "starting"], // 600 seconds old
  ["12:49:59", "interrupted"], // 601 seconds old
];

test("an unclaimed run turns interrupted only once it is over ten minutes old", () => {
  const runs = UNCLAIMED_AGES.flatMap(([time]) => [
    liveRun(`iso-${time}`, "pending", null, `2026-11-25T${time}Z`),
    liveRun(`plain-${time}`, "pending", null, `2026-11-25 ${time}`),
  ]);
  const states = restartRuns(runs, HOST, NOW).map((entry) => [entry.run.id, entry.state]);
  const expected = UNCLAIMED_AGES.flatMap(([time, state]) => [
    [`iso-${time}`, state],
    [`plain-${time}`, state],
  ]);
  assert.deepEqual(states, expected);
});

test("a paused run waits, and a process this console cannot check counts as running", () => {
  const owner = { host: "OtherPc", pid: 1 };
  const states = restartRuns(
    [
      liveRun("asking", "paused", owner),
      liveRun("remote", "running", owner),
      liveRun("unlisted", "running", { host: "BW_Laptop", pid: 1 }),
    ],
    { ...HOST, supported: false },
    NOW,
  ).map((entry) => entry.state);
  assert.deepEqual(states, ["waiting", "running", "running"]);
});

test("a restart is safe only when nothing runs and no task can start a run", () => {
  const quiet = { paused: true, firing: 0 };
  assert.deepEqual(restartVerdict(quiet, [{ state: "running" }, { state: "waiting" }]), { verdict: "busy", busy: 1 });
  assert.deepEqual(
    restartVerdict({ paused: false, firing: 2 }, [{ state: "interrupted" }]),
    { verdict: "unpaused", busy: 0 },
  );
  // A task the pause could not turn off can still start a run.
  assert.deepEqual(restartVerdict({ paused: true, firing: 1 }, []), { verdict: "unpaused", busy: 0 });
  assert.deepEqual(restartVerdict(quiet, [{ state: "waiting" }]), { verdict: "safe", busy: 0 });
  // Nothing on, even without a pause, is safe.
  assert.deepEqual(restartVerdict({ paused: false, firing: 0 }, []), { verdict: "safe", busy: 0 });
  assert.deepEqual(restartVerdict({ paused: false, firing: 0 }, [{ state: "starting" }]), { verdict: "busy", busy: 1 });
});
