import assert from "node:assert/strict";
import { test } from "node:test";

import { modelHolds, paceView, paceViews, percent, slowdownView } from "../beehaiive/web/console/pace-model.js";

const NOW = Date.parse("2026-12-04T21:00:00Z");
const RAMPING = {
  state: "ramping",
  usedPercent: 37,
  evenPercent: 28.72,
  capPercent: 55.11,
  updatedAt: "2026-12-04T20:57:00Z",
  resetsAt: "2026-12-09T21:00:00Z",
  holdMaxSeconds: 150,
  holdSeconds: { opus: 47.1, fable: 47.1, sonnet: 23.5, haiku: 9.4 },
};
const RECENT = {
  windowSeconds: 1800,
  heldSeconds: 4831,
  measuredHeldSeconds: 4531,
  workedSeconds: 2208,
  slowdown: 0.672,
  streams: 4,
  holding: 2,
};
const QUIET = {
  windowSeconds: 1800,
  heldSeconds: 0,
  measuredHeldSeconds: 0,
  workedSeconds: 0,
  slowdown: 0,
  streams: 0,
  holding: 0,
};

test("percent keeps one decimal only when it has one", () => {
  assert.equal(percent(37), "37%");
  assert.equal(percent(28.72), "28.7%");
  assert.equal(percent(55.04), "55%");
});

test("modelHolds names models with the same hold together", () => {
  assert.equal(modelHolds(RAMPING.holdSeconds), "opus, fable 47s, sonnet 24s, haiku 9s");
  assert.equal(modelHolds({ opus: 150, sonnet: 150 }), "150s for every model");
});

test("slowdownView gives the share of time held and how much longer work took", () => {
  const view = slowdownView(RECENT);
  assert.equal(view.text, "Slows work 67%");
  assert.equal(
    view.note,
    "Last 30 min: 4 sessions and helpers held 1h 20m, 2 holding now. Between holds they worked 36m 48s " +
      "against 1h 15m held, so 67% of their time went to holds and work took 3.0x as long.",
  );
});

test("slowdownView without holds, or without measured work", () => {
  assert.equal(slowdownView(QUIET).text, "No slowdown");
  assert.equal(slowdownView(QUIET).note, "No session held in the last 30 min.");
  const unmeasured = slowdownView({ ...QUIET, heldSeconds: 60, slowdown: null, streams: 1 });
  assert.equal(unmeasured.text, "Slowdown not measured yet");
  const one = slowdownView({ ...RECENT, streams: 1, holding: 0, slowdown: 0.995 });
  assert.match(one.note, /^Last 30 min: 1 session or helper held .*, so 100% of their time went to holds\.$/);
});

test("paceView of a ramping gate shows limits, the hold and the slowdown", () => {
  const view = paceView({ gate: RAMPING, recent: RECENT }, NOW);
  assert.equal(view.tone, "ramping");
  assert.equal(view.status, "Ramping");
  assert.deepEqual(view.meter, { used: 37, even: 28.72, cap: 55.11 });
  assert.equal(view.limits, "37% used, even 28.7%, cap 55.1%");
  assert.equal(view.hold, "47s hold per batch");
  assert.equal(view.slowdown, "Slows work 67%");
  const details = Object.fromEntries(view.details);
  assert.equal(details["Hold per batch"], "opus, fable 47s, sonnet 24s, haiku 9s, at most 150s");
  assert.match(details["Weekly reset"], /, in 5d 0h$/);
  assert.equal(details["Usage feed"], "Updated 3m 00s ago");
});

test("paceView names each gate state in words as well as a tone", () => {
  const states = {
    "no-lead": ["clear", "No holds"],
    capped: ["capped", "At cap"],
    off: ["off", "Off"],
    "no-feed": ["unknown", "No usage feed"],
    unreadable: ["unknown", "Unreadable"],
  };
  for (const [state, [tone, status]] of Object.entries(states)) {
    const gate = ["no-lead", "capped"].includes(state) ? { ...RAMPING, state } : { state, detail: "boom" };
    const view = paceView({ gate, recent: QUIET }, NOW);
    assert.deepEqual([view.tone, view.status], [tone, status], state);
  }
});

test("paceView of a gate that holds nothing", () => {
  const noLead = { ...RAMPING, state: "no-lead", holdSeconds: { opus: 0, haiku: 0 } };
  assert.equal(paceView({ gate: noLead, recent: QUIET }, NOW).hold, "No hold per batch");
  const off = paceView({ gate: { state: "off" }, recent: QUIET }, NOW);
  assert.equal(off.meter, null);
  assert.equal(off.hold, "Pacing is switched off, so no session is held.");
  const unreadable = paceView({ gate: { state: "unreadable", detail: "NameError: oops" }, recent: QUIET }, NOW);
  assert.deepEqual(unreadable.details[0], ["Why", "NameError: oops"]);
});

test("paceView shows no card without a gate to show", () => {
  assert.equal(paceView({ gate: { state: "missing" }, recent: QUIET }, NOW), null);
  assert.equal(paceView(null, NOW), null);
  assert.equal(paceView({}, NOW), null);
});

test("paceViews keeps Claude slowdown and shows Codex's per-tool estimate separately", () => {
  const codex = {
    gate: { state: "pacing", usedPercent: 37, evenPercent: 28.72, capPercent: 55.11,
      holdSeconds: 48, resetsAt: "2026-12-09T21:00:00Z" },
  };
  const views = paceViews({ gate: RAMPING, recent: RECENT, codex }, NOW);
  assert.deepEqual(views.map(({ name }) => name), ["Claude Code", "Codex"]);
  assert.equal(views[0].slowdown, "Slows work 67%");
  assert.equal(views[1].hold, "48s hold after a tool call");
  assert.equal(views[1].slowdown, undefined);
  assert.deepEqual(views[1].details.map(([name]) => name), ["Weekly reset"]);
  assert.deepEqual(paceViews({ gate: { state: "missing" }, codex }, NOW).map(({ name }) => name), ["Codex"]);
  assert.deepEqual(paceViews({ gate: RAMPING }, NOW).map(({ name }) => name), ["Claude Code"]);
});
