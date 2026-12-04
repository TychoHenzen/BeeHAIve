import assert from "node:assert/strict";
import { test } from "node:test";

import {
  bindingInputOptions,
  bindingInputs,
  capacityConflicts,
  inputRows,
  intervalParts,
  intervalSeconds,
  projectForFolder,
  resourceChoices,
  SELF_BINDING,
} from "../beehaiive/web/console/binding-model.js";

const BINDINGS = [
  {
    name: "cc-build",
    workflow: "pbi-build-queue",
    path: "/t/cc-build.json",
    resource: "pbi:g/o/cc:build",
    capacity: 1,
  },
  {
    name: "cc-build-2",
    workflow: "pbi-build-queue",
    path: "/t/cc-build-2.json",
    resource: "pbi:g/o/cc:build",
    capacity: 2,
  },
  {
    name: "cc-merge",
    workflow: "pbi-merge-queue",
    path: "/t/cc-merge.json",
    resource: "pbi:g/o/cc:merge",
    capacity: 1,
  },
];

test("an interval shows in hours when it is whole hours, and reads back in seconds", () => {
  assert.deepEqual(intervalParts(86400), { amount: 24, unit: "hours" });
  assert.deepEqual(intervalParts(1800), { amount: 30, unit: "minutes" });
  assert.deepEqual(intervalParts(null), { amount: 30, unit: "minutes" });
  assert.equal(intervalSeconds({ amount: "4", unit: "hours" }), 14400);
  assert.equal(intervalSeconds({ amount: "1.5", unit: "minutes" }), 90);
});

test("a binding's folder finds its project whatever the case or trailing separator", () => {
  const projects = [
    { id: "a", default_cwd: "C:\\Development\\Projects\\cardcleaner" },
    { id: "b", default_cwd: "C:/src/BeeHAIve/" },
  ];
  assert.equal(projectForFolder(projects, "c:\\development\\projects\\CardCleaner\\")?.id, "a");
  assert.equal(projectForFolder(projects, "C:\\src\\BeeHAIve")?.id, "b");
  assert.equal(projectForFolder(projects, "C:\\elsewhere"), null);
  assert.equal(projectForFolder(projects, ""), null);
});

test("resource choices put the suggestion first and say who shares each one", () => {
  const choices = resourceChoices(BINDINGS, {
    self: "cc-merge",
    suggested: "pbi:g/o/cc:merge",
    current: "pbi:g/o/cc:merge",
  });
  assert.deepEqual(choices, [
    { value: "pbi:g/o/cc:merge", sharedWith: [], capacity: null },
    { value: "pbi:g/o/cc:build", sharedWith: ["cc-build", "cc-build-2"], capacity: null },
  ]);
  const agreed = resourceChoices(BINDINGS.slice(0, 1), { self: "new", suggested: "", current: "" });
  assert.deepEqual(agreed, [{ value: "pbi:g/o/cc:build", sharedWith: ["cc-build"], capacity: 1 }]);
});

test("a capacity that differs from any saved binding on the resource, its own file included, is a conflict", () => {
  assert.deepEqual(
    capacityConflicts(BINDINGS, { resource: "pbi:g/o/cc:build", capacity: 1 }),
    [{ name: "cc-build-2", capacity: 2 }],
  );
  // Raising a binding's own capacity on the resource it already fired on.
  assert.deepEqual(
    capacityConflicts(BINDINGS, { resource: "pbi:g/o/cc:merge", capacity: 5 }),
    [{ name: "cc-merge", capacity: 1 }],
  );
  assert.deepEqual(capacityConflicts(BINDINGS, { resource: "pbi:g/o/cc:merge", capacity: 1 }), []);
  assert.deepEqual(capacityConflicts(BINDINGS, { resource: "pbi:g/o/cc:new", capacity: 3 }), []);
});

test("input rows follow the declared inputs and keep what the file has beyond them", () => {
  const declared = [
    { name: "repo_host", required: true, default: null, description: "Host" },
    { name: "build_queue_binding", required: false, default: null, description: "" },
  ];
  const rows = inputRows(
    declared,
    { repo_host: "github.com", build_queue_binding: "/t/me.json", legacy: "1" },
    "/t/me.json",
  );
  assert.deepEqual(
    rows.map((row) => [row.name, row.kind, row.value, row.extra]),
    [
      ["repo_host", "text", "github.com", false],
      ["build_queue_binding", "binding", SELF_BINDING, false],
      ["legacy", "text", "1", true],
    ],
  );
  const unknown = inputRows(null, { a: "1" }, "");
  assert.deepEqual(unknown.map((row) => [row.name, row.extra]), [["a", false]]);
});

test("saved inputs drop empty rows and turn this binding into its own file", () => {
  const rows = [
    { name: "a", value: " x " },
    { name: "b", value: "" },
    { name: "self", value: SELF_BINDING },
  ];
  assert.deepEqual(bindingInputs(rows, "/t/new-name.json"), { a: "x", self: "/t/new-name.json" });
});

test("a binding input offers this binding, the others, and a path no binding has", () => {
  const options = bindingInputOptions(BINDINGS, { self: "cc-merge", required: false, value: "/t/gone.json" });
  assert.deepEqual(
    options.map((option) => option.value),
    ["", SELF_BINDING, "/t/cc-build.json", "/t/cc-build-2.json", "/t/gone.json"],
  );
  assert.equal(options.at(-1).label, "/t/gone.json (no such binding)");
  assert.equal(options[2].label, "cc-build (pbi-build-queue)");
  assert.equal(bindingInputOptions([], { self: "x", required: true, value: "" })[0].value, SELF_BINDING);
});
