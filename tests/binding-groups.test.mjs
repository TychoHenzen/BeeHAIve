import assert from "node:assert/strict";
import { test } from "node:test";

import {
  folderKey,
  groupBindings,
  scheduleState,
  switchPlan,
  switchSummary,
} from "../beehaiive/web/console/binding-groups.js";

test("folderKey treats slashes, case and a trailing slash as one", () => {
  assert.equal(folderKey("C:\\Dev\\Repo\\"), "c:/dev/repo");
  assert.equal(folderKey(" c:/dev//repo "), "c:/dev/repo");
  assert.equal(folderKey(null), "");
});

test("groupBindings groups by folder, named after the Archon project", () => {
  const bindings = [
    { name: "wo-build", cwd: "C:\\Dev\\write-off" },
    { name: "broken", error: "This file is not a binding.", cwd: null },
    { name: "ah-review", cwd: "C:\\Dev\\archon-home" },
    { name: "wo-merge", cwd: "c:/dev/write-off/" },
    { name: "loose", cwd: null },
  ];
  const projects = [
    { name: "Write Off", default_cwd: "C:\\Dev\\write-off" },
    { name: "Shadowed", default_cwd: "c:\\dev\\write-off" },
    { name: 7, default_cwd: "C:\\Dev\\archon-home" },
    null,
  ];

  const groups = groupBindings(bindings, projects);

  assert.deepEqual(
    groups.map((g) => [g.label, g.cwd, g.bindings.map((b) => b.name)]),
    [
      // Unnamed by any project: the folder's own name.
      ["archon-home", "C:\\Dev\\archon-home", ["ah-review"]],
      ["Write Off", "C:\\Dev\\write-off", ["wo-build", "wo-merge"]],
      ["No project", null, ["broken", "loose"]],
    ],
  );
  assert.deepEqual(groupBindings([], null), []);
});

test("scheduleState reads a binding's task as a switch", () => {
  const binding = { name: "a" };
  assert.equal(scheduleState(binding, { state: "Ready" }), "on");
  assert.equal(scheduleState(binding, { state: "Running" }), "on");
  assert.equal(scheduleState(binding, { state: "Disabled" }), "off");
  assert.equal(scheduleState(binding, { state: "Disabled", held: true }), "held");
  assert.equal(scheduleState(binding, null), "none");
  const broken = { name: "a", error: "bad" };
  assert.equal(scheduleState(broken, { state: "Ready" }), "broken");
});

test("switchPlan sorts bindings into what each bulk switch changes", () => {
  const tasks = {
    on: { state: "Ready" },
    off: { state: "Disabled" },
    held: { state: "Disabled", held: true },
  };
  const bindings = [
    { name: "on" },
    { name: "held" },
    { name: "off" },
    { name: "none" },
    { name: "bad", error: "x" },
  ];

  const plan = switchPlan(bindings, (name) => tasks[name] ?? null);

  // Disabling a held binding keeps it off after Resume; Enable all leaves it
  // to Resume.
  assert.deepEqual(plan, {
    on: ["on"],
    held: ["held"],
    resume: ["off"],
    create: ["none"],
    disable: ["on", "held"],
  });
  assert.equal(
    switchSummary(plan, 5),
    "1 of 5 on, 1 paused, 1 disabled, 1 not scheduled",
  );
  const allOn = { on: ["a"], held: [], resume: [], create: [], disable: ["a"] };
  assert.equal(switchSummary(allOn, 1), "1 of 1 on");
});
