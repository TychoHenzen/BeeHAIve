import assert from "node:assert/strict";
import { test } from "node:test";

import {
  batches,
  extraIssue,
  foldIdle,
  idleSummary,
  OUTCOME_BATCH,
  outcomeBadge,
  outcomeLine,
  outcomeOf,
  outcomesToRead,
  repositoryUrl,
} from "../beehaiive/web/console/run-outcomes.js";

const run = (id, workflow = "pbi-merge-queue", status = "completed") => ({ id, workflow_name: workflow, status });

test("a finished run is named by what it did, a live one by its status", () => {
  assert.deepEqual(outcomeBadge(run("a"), { kind: "worked" }), { tone: "worked", label: "did work" });
  assert.deepEqual(outcomeBadge(run("a"), { kind: "worked", held: true }), { tone: "held", label: "did work, held" });
  assert.deepEqual(outcomeBadge(run("a"), { kind: "scripted" }), { tone: "scripted", label: "script only" });
  assert.deepEqual(outcomeBadge(run("a"), { kind: "scripted", held: true }), { tone: "held", label: "script only, held" });
  assert.deepEqual(outcomeBadge(run("a"), { kind: "idle" }), { tone: "idle", label: "nothing to do" });
  assert.deepEqual(outcomeBadge(run("a"), { kind: "unclear" }), { tone: "completed", label: "completed" });
  assert.deepEqual(outcomeBadge(run("a", "x", "running"), { kind: "active" }), { tone: "running", label: "running" });
  assert.deepEqual(outcomeBadge(run("a", "x", "failed"), null), { tone: "failed", label: "failed" });
});

test("a failure line names its node and says when the network was to blame", () => {
  assert.deepEqual(
    outcomeLine({ kind: "failed", headline: "GitHub could not be reached", causeNode: "pick", transient: true }),
    {
      tone: "transient",
      text: "GitHub could not be reached (in pick)",
    },
  );
  assert.deepEqual(
    outcomeLine({ kind: "cancelled", headline: "boom", causeNode: null, transient: false }),
    { tone: "failed", text: "boom" },
  );
  assert.deepEqual(outcomeLine({ kind: "worked", headline: "#5 moved" }), { tone: "worked", text: "#5 moved" });
  assert.equal(outcomeLine({ kind: "idle", headline: "" }), null);
  assert.equal(outcomeLine(null), null);
});

// An outcome as the server sends it, read while the run was `status`.
const read = (kind, status = "completed") => ({ kind, status });

test("consecutive idle checks fold into one entry and order is kept", () => {
  const runs = [run("1"), run("2"), run("3", "pbi-build-queue"), run("4"), run("5")];
  const outcomes = { 1: read("idle"), 2: read("idle"), 3: read("worked"), 4: read("idle") };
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

test("only runs not read yet, still going, or changed since are asked about again", () => {
  const runs = [run("1"), run("2", "q", "running"), run("3"), run("4", "q", "cancelled")];
  const known = { 1: read("idle"), 2: read("active", "running"), 4: read("failed", "failed") };
  assert.deepEqual(outcomesToRead(runs, known), ["2", "3", "4"]);
  assert.deepEqual(outcomesToRead(null, null), []);
});

test("an outcome read under another status no longer describes the run", () => {
  const failed = read("failed", "failed");
  // Abandoned after it failed: Archon now lists the run as cancelled.
  assert.equal(outcomeOf(run("a", "q", "cancelled"), { a: failed }), null);
  // Resumed after it failed: the run is running again under the same id.
  assert.equal(outcomeOf(run("a", "q", "running"), { a: failed }), null);
  assert.equal(outcomeOf(run("a", "q", "failed"), { a: failed }), failed);
  assert.equal(outcomeOf(run("a"), {}), null);
  assert.equal(outcomeOf(run("a"), null), null);
  // A stale outcome never folds a run into an idle group.
  const [entry] = foldIdle([run("a", "q", "running")], { a: read("idle") });
  assert.deepEqual([entry.type, entry.outcome], ["run", null]);
});

test("ids go to the outcomes endpoint in batches it accepts", () => {
  const ids = Array.from({ length: 450 }, (_, i) => `id${i}`);
  assert.deepEqual(
    batches(ids).map((batch) => batch.length),
    [OUTCOME_BATCH, OUTCOME_BATCH, 50],
  );
  assert.deepEqual(batches([]), []);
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
