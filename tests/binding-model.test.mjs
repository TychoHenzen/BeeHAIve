import assert from "node:assert/strict";
import { test } from "node:test";

import {
  BINDING_PRESETS,
  bindingInputOptions,
  bindingInputs,
  capacityConflicts,
  fireSummary,
  formatInterval,
  inputRows,
  intervalParts,
  intervalSeconds,
  joinPath,
  presetBinding,
  projectForFolder,
  repoFromUrl,
  resourceChoices,
  SELF_BINDING,
  suggestedResource,
} from "../beehaiive/web/console/binding-model.js";

test("repoFromUrl reads https and ssh remotes", () => {
  assert.deepEqual(repoFromUrl("https://github.com/TychoHenzen/BeeHAIve.git"), { host: "github.com", path: "TychoHenzen/BeeHAIve" });
  assert.deepEqual(repoFromUrl("git@github.com:o/r.git"), { host: "github.com", path: "o/r" });
  assert.equal(repoFromUrl("not a url"), null);
  assert.equal(repoFromUrl(undefined), null);
});

test("joinPath keeps the folder's own separator", () => {
  assert.equal(joinPath("C:\\Users\\me\\.archon\\triggers", "a.json"), "C:\\Users\\me\\.archon\\triggers\\a.json");
  assert.equal(joinPath("/home/me/triggers/", "a.json"), "/home/me/triggers/a.json");
});

test("a build queue preset names its own file and the repository", () => {
  const project = { name: "BeeHAIve", default_cwd: "C:\\src\\BeeHAIve", repository_url: "https://github.com/o/BeeHAIve" };
  const filled = presetBinding("build-queue", { project, directory: "C:\\h\\triggers", hostId: "local" });
  assert.equal(filled.name, "beehaive-build-queue");
  assert.equal(filled.workflow, "archon-build-queue");
  assert.equal(filled.resource, "forge:github.com/o/BeeHAIve:build");
  assert.equal(filled.cwd, "C:\\src\\BeeHAIve");
  assert.deepEqual(filled.inputs, {
    repo_host: "github.com",
    repo_path: "o/BeeHAIve",
    build_queue_binding: "C:\\h\\triggers\\beehaive-build-queue.json",
  });
});

test("a merge queue preset points at its sibling build queue", () => {
  const project = { name: "x", default_cwd: "/x", repository_url: "git@github.com:o/x.git" };
  const filled = presetBinding("merge-queue", { project, directory: "/t", hostId: "local" });
  assert.equal(filled.overlap, "queue");
  assert.equal(filled.isolation, "default");
  assert.equal(filled.inputs.merge_queue_binding, "/t/x-merge-queue.json");
  assert.equal(filled.inputs.build_queue_binding, "/t/x-build-queue.json");
});

test("the cleanup and daily review presets are per machine and every preset has a workflow", () => {
  const filled = presetBinding("worktree-cleanup", { project: { name: "My Repo!" }, directory: "/t", hostId: "pc1" });
  assert.equal(filled.workflow, "worktree-cleanup");
  assert.equal(filled.resource, "worktree-cleanup:pc1");
  assert.equal(filled.name, "my-repo-worktree-cleanup");
  assert.deepEqual(filled.inputs, { include_closed: "false" });
  const project = { name: "archon-home", default_cwd: "C:\\src\\archon-home", repository_url: "https://github.com/o/archon-home" };
  const review = presetBinding("daily-review", { project, directory: "/t", hostId: "pc1" });
  assert.deepEqual(
    [review.name, review.workflow, review.resource, review.intervalSeconds, review.capacity, review.overlap, review.isolation, review.cwd],
    ["archon-home-daily-review", "daily-review", "daily-review:pc1", 86400, 1, "skip", "default", "C:\\src\\archon-home"],
  );
  assert.deepEqual(review.inputs, {});
  assert.equal(presetBinding("discoveries", { project: { name: "--" }, directory: "/t", hostId: "h" }).name, "project-discoveries");
  assert.equal(filled.cwd, "");
  for (const preset of Object.values(BINDING_PRESETS)) {
    assert.match(preset.workflow, /^[a-z][a-z0-9-]+$/);
    assert.ok(preset.intervalSeconds >= 60);
  }
  assert.equal(presetBinding("discoveries", { project: null, directory: "/t", hostId: "h" }).name, "project-discoveries");
});

test("each pbi queue preset gets its own resource, one run at a time and no inputs", () => {
  const project = { name: "CardCleaner", default_cwd: "C:\\src\\cc", repository_url: "https://github.com/o/CardCleaner" };
  const filled = ["refine", "build", "merge", "discovery", "upkeep"].map((queue) =>
    presetBinding(`pbi-${queue}-queue`, { project, directory: "C:\\h\\triggers", hostId: "local" }),
  );
  assert.deepEqual(
    filled.map(({ name, workflow, resource, intervalSeconds }) => [name, workflow, resource, intervalSeconds]),
    [
      ["cardcleaner-pbi-refine-queue", "pbi-refine-queue", "pbi:github.com/o/CardCleaner:refine", 1800],
      ["cardcleaner-pbi-build-queue", "pbi-build-queue", "pbi:github.com/o/CardCleaner:build", 1800],
      ["cardcleaner-pbi-merge-queue", "pbi-merge-queue", "pbi:github.com/o/CardCleaner:merge", 1800],
      ["cardcleaner-pbi-discovery-queue", "pbi-discovery-queue", "pbi:github.com/o/CardCleaner:discovery", 14400],
      ["cardcleaner-pbi-upkeep-queue", "pbi-upkeep-queue", "pbi:github.com/o/CardCleaner:upkeep", 86400],
    ],
  );
  for (const binding of filled) {
    assert.equal(binding.capacity, 1);
    assert.equal(binding.overlap, "skip");
    assert.equal(binding.isolation, "worktree");
    assert.equal(binding.cwd, "C:\\src\\cc");
    assert.deepEqual(binding.inputs, {});
  }
});

test("fireSummary makes a refused fire the card's error and leaves the rest quiet", () => {
  const stuck = { state: "stuck", detail: "Archon holds r at capacity 1.", receivedAt: "2026-11-25T18:58:30.267Z" };
  assert.deepEqual(fireSummary(stuck), { tone: "error", lead: "Stuck: Archon refused its last fire", detail: "Archon holds r at capacity 1." });
  assert.deepEqual(fireSummary({ state: "ok", detail: "Archon started its workflow.", receivedAt: "2026-11-25T18:58:30.267Z" }), {
    tone: "muted",
    lead: "Last fire",
    detail: "Archon started its workflow.",
  });
  assert.deepEqual(fireSummary({ state: "quiet", detail: "No recent fire." }), { tone: "muted", lead: "", detail: "No recent fire." });
  assert.equal(fireSummary(undefined), null);
});

test("formatInterval picks the largest whole unit", () => {
  assert.equal(formatInterval(1800), "every 30 min");
  assert.equal(formatInterval(14400), "every 4 h");
  assert.equal(formatInterval(90), "every 90 s");
  assert.equal(formatInterval(0), "");
  assert.equal(formatInterval(null), "");
});

test("an interval shows in hours when it is whole hours, and reads back in seconds", () => {
  assert.deepEqual(intervalParts(86400), { amount: 24, unit: "hours" });
  assert.deepEqual(intervalParts(1800), { amount: 30, unit: "minutes" });
  assert.deepEqual(intervalParts(null), { amount: 30, unit: "minutes" });
  assert.equal(intervalSeconds({ amount: "4", unit: "hours" }), 14400);
  assert.equal(intervalSeconds({ amount: "1.5", unit: "minutes" }), 90);
});

test("a binding's folder finds its project whatever the case or trailing separator", () => {
  const projects = [{ id: "a", default_cwd: "C:\\Development\\Projects\\cardcleaner" }, { id: "b", default_cwd: "C:/src/BeeHAIve/" }];
  assert.equal(projectForFolder(projects, "c:\\development\\projects\\CardCleaner\\")?.id, "a");
  assert.equal(projectForFolder(projects, "C:\\src\\BeeHAIve")?.id, "b");
  assert.equal(projectForFolder(projects, "C:\\elsewhere"), null);
  assert.equal(projectForFolder(projects, ""), null);
});

test("the suggested resource follows a preset, else the workflow on the repository", () => {
  const project = { name: "CardCleaner", repository_url: "https://github.com/o/CardCleaner.git" };
  assert.equal(suggestedResource("pbi-build-queue", project, "local"), "pbi:github.com/o/CardCleaner:build");
  assert.equal(suggestedResource("worktree-cleanup", { name: "x" }, "pc1"), "worktree-cleanup:pc1");
  assert.equal(suggestedResource("my-flow", project, "local"), "my-flow:github.com/o/CardCleaner");
  assert.equal(suggestedResource("pbi-build-queue", { name: "No Repo" }, "local"), "pbi-build-queue:no-repo");
  assert.equal(suggestedResource("", project, "local"), "");
});

test("a repository preset on a project without a repository claims the project's own resource", () => {
  const filled = presetBinding("pbi-refine-queue", { project: { name: ".archon", default_cwd: "C:\\a" }, directory: "/t", hostId: "local" });
  assert.equal(filled.resource, "pbi-refine-queue:archon");
});

const BINDINGS = [
  { name: "cc-build", workflow: "pbi-build-queue", path: "/t/cc-build.json", resource: "pbi:g/o/cc:build", capacity: 1 },
  { name: "cc-build-2", workflow: "pbi-build-queue", path: "/t/cc-build-2.json", resource: "pbi:g/o/cc:build", capacity: 2 },
  { name: "cc-merge", workflow: "pbi-merge-queue", path: "/t/cc-merge.json", resource: "pbi:g/o/cc:merge", capacity: 1 },
];

test("resource choices put the suggestion first and say who shares each one", () => {
  const choices = resourceChoices(BINDINGS, { self: "cc-merge", suggested: "pbi:g/o/cc:merge", current: "pbi:g/o/cc:merge" });
  assert.deepEqual(choices, [
    { value: "pbi:g/o/cc:merge", sharedWith: [], capacity: null },
    { value: "pbi:g/o/cc:build", sharedWith: ["cc-build", "cc-build-2"], capacity: null },
  ]);
  const agreed = resourceChoices(BINDINGS.slice(0, 1), { self: "new", suggested: "", current: "" });
  assert.deepEqual(agreed, [{ value: "pbi:g/o/cc:build", sharedWith: ["cc-build"], capacity: 1 }]);
});

test("a capacity that differs from any saved binding on the resource, its own file included, is a conflict", () => {
  assert.deepEqual(capacityConflicts(BINDINGS, { resource: "pbi:g/o/cc:build", capacity: 1 }), [{ name: "cc-build-2", capacity: 2 }]);
  // Raising a binding's own capacity on the resource it already fired on.
  assert.deepEqual(capacityConflicts(BINDINGS, { resource: "pbi:g/o/cc:merge", capacity: 5 }), [{ name: "cc-merge", capacity: 1 }]);
  assert.deepEqual(capacityConflicts(BINDINGS, { resource: "pbi:g/o/cc:merge", capacity: 1 }), []);
  assert.deepEqual(capacityConflicts(BINDINGS, { resource: "pbi:g/o/cc:new", capacity: 3 }), []);
});

test("input rows follow the declared inputs and keep what the file has beyond them", () => {
  const declared = [
    { name: "repo_host", required: true, default: null, description: "Host" },
    { name: "build_queue_binding", required: false, default: null, description: "" },
  ];
  const rows = inputRows(declared, { repo_host: "github.com", build_queue_binding: "/t/me.json", legacy: "1" }, "/t/me.json");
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
