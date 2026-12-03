import assert from "node:assert/strict";
import { test } from "node:test";

import {
  extraIssue,
  foldIdle,
  idleSummary,
  outcomeBadge,
  outcomeLine,
  outcomesToRead,
  repositoryUrl,
} from "../beehaiive/web/console/run-outcomes.js";

const run = (id, workflow = "pbi-merge-queue", status = "completed") => ({ id, workflow_name: workflow, status });

test("a finished run is named by what it did, a live one by its status", () => {
  assert.deepEqual(outcomeBadge(run("a"), { kind: "worked" }), { tone: "worked", label: "did work" });
  assert.deepEqual(outcomeBadge(run("a"), { kind: "worked", held: true }), { tone: "held", label: "did work, held" });
  assert.deepEqual(outcomeBadge(run("a"), { kind: "idle" }), { tone: "idle", label: "nothing to do" });
  assert.deepEqual(outcomeBadge(run("a"), { kind: "unclear" }), { tone: "completed", label: "completed" });
  assert.deepEqual(outcomeBadge(run("a", "x", "running"), { kind: "active" }), { tone: "running", label: "running" });
  assert.deepEqual(outcomeBadge(run("a", "x", "failed"), null), { tone: "failed", label: "failed" });
});

test("a failure line names its node and says when the network was to blame", () => {
  assert.deepEqual(outcomeLine({ kind: "failed", headline: "GitHub could not be reached", causeNode: "pick", transient: true }), {
    tone: "transient",
    text: "GitHub could not be reached (in pick)",
  });
  assert.deepEqual(outcomeLine({ kind: "cancelled", headline: "boom", causeNode: null, transient: false }), { tone: "failed", text: "boom" });
  assert.deepEqual(outcomeLine({ kind: "worked", headline: "#5 moved" }), { tone: "worked", text: "#5 moved" });
  assert.equal(outcomeLine({ kind: "idle", headline: "" }), null);
  assert.equal(outcomeLine(null), null);
});

test("consecutive idle checks fold into one entry and order is kept", () => {
  const runs = [run("1"), run("2"), run("3", "pbi-build-queue"), run("4"), run("5")];
  const outcomes = { 1: { kind: "idle" }, 2: { kind: "idle" }, 3: { kind: "worked" }, 4: { kind: "idle" } };
  const entries = foldIdle(runs, outcomes);
  assert.deepEqual(
    entries.map((e) => (e.type === "idle" ? e.runs.map((r) => r.id) : e.run.id)),
    [["1", "2"], "3", ["4"], "5"],
  );
  assert.equal(entries[3].outcome, null);
  assert.equal(foldIdle(runs, outcomes, false).length, 5);
  assert.deepEqual(foldIdle(null, null), []);
});

test("an idle group says how many checks and of which workflows", () => {
  const runs = [run("1", "b"), run("2", "a"), run("3", "b"), run("4", "c")];
  assert.deepEqual(idleSummary(runs), { title: "4 idle checks", detail: "b 2, a 1, c 1" });
  assert.deepEqual(idleSummary([run("1")]), { title: "1 idle check", detail: "pbi-merge-queue 1" });
  assert.deepEqual(idleSummary(null), { title: "0 idle checks", detail: "" });
});

test("only runs not read yet or still going are asked about again", () => {
  const runs = [run("1"), run("2"), run("3")];
  assert.deepEqual(outcomesToRead(runs, { 1: { kind: "idle" }, 2: { kind: "active" } }), ["2", "3"]);
  assert.deepEqual(outcomesToRead(null, null), []);
});

test("issue links need an owner/name project and skip an issue the headline names", () => {
  assert.equal(repositoryUrl("TychoHenzen/write-off"), "https://github.com/TychoHenzen/write-off");
  assert.equal(repositoryUrl("write-off"), null);
  assert.equal(repositoryUrl(undefined), null);
  assert.equal(extraIssue({ issue: 5, headline: "#5 moved to the merge queue" }), null);
  assert.equal(extraIssue({ issue: 5, headline: "#55 moved" }), 5);
  assert.equal(extraIssue({ issue: 5 }), 5);
  assert.equal(extraIssue({ issue: null, headline: "" }), null);
  assert.equal(extraIssue(null), null);
});
