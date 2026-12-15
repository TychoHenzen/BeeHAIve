import assert from "node:assert/strict";
import { test } from "node:test";

import {
  itemAnswerBody,
  itemKey,
  itemLines,
  itemRefusal,
  itemRun,
  failedParts,
  failedToRead,
  itemText,
  itemWorkflow,
  questionGroupKey,
  questionGroups,
} from "../beehaiive/web/console/queue-model.js";

// One item exactly as Archon 0.16's GET /api/runs/attention listed it on
// 2026-12-03, with the message cut short. The run's id, workflow and
// occurrence sit under `run`, not at the top: reading them from the top is
// what posted answers to /runs/undefined/answer.
const SPEC_APPROVAL = {
  kind: "attention",
  ref: "cdb75d76-e8a7-43e6-91d8-7d4725ebcd76:e91483ba-456d-4743-b3f8-93a606968591",
  project: {
    key: "TychoHenzen/write-off",
    codebaseId: "5df3d0c1cff3bab969088ce5267b45b7",
    name: "TychoHenzen/write-off",
  },
  revision: 1,
  labels: { stage: "pbi", kind: "approval" },
  pausedAt: "2026-12-03T01:30:07.489Z",
  run: {
    id: "cdb75d76-e8a7-43e6-91d8-7d4725ebcd76",
    workflow: "pbi-ask",
    parentRunId: null,
    fanOut: null,
    context: { artifactsDir: null, transcript: null, workingPath: "C:/Development/Projects/write-off", branch: null },
    node: "approve",
    occurrence: "e91483ba-456d-4743-b3f8-93a606968591",
  },
  message: "Spec approval for #58: do the examples below describe what you want built?",
  form: "multi_select",
  options: [
    { id: "approve", label: "Approve", does: "Record the approval and move the issue to Todo for the build queue" },
    {
      id: "revise",
      label: "Revise",
      does: "Send the examples back to refinement with what you write in the box, and see them again",
    },
  ],
};

test("an item's run and workflow come from wherever its kind puts them", () => {
  assert.deepEqual(itemRun(SPEC_APPROVAL), { id: "cdb75d76-e8a7-43e6-91d8-7d4725ebcd76", workflow: "pbi-ask" });
  assert.equal(itemWorkflow(SPEC_APPROVAL), "pbi-ask");
  const leftBy = { kind: "attention", ref: "a1", askedIn: { runId: "r2", workflow: "pbi-refine" } };
  assert.deepEqual(itemRun(leftBy), { id: "r2", workflow: "pbi-refine" });
  assert.deepEqual(
    itemRun({ kind: "overdue_wait", waitingIn: { runId: "r3", workflow: "w" } }),
    { id: "r3", workflow: "w" },
  );
  assert.deepEqual(
    itemRun({ kind: "stopped", stoppedIn: { runId: "r4", workflow: "w", outcome: null } }),
    { id: "r4", workflow: "w" },
  );
  const refused = { kind: "refused_start", start: { workflow: "pbi-build", itemKey: "#7" } };
  assert.equal(itemRun(refused), null);
  assert.equal(itemWorkflow(refused), "pbi-build");
  assert.equal(itemRun(null), null);
});

test("a queue item is answered by its ref, with only what its form takes", () => {
  assert.deepEqual(itemAnswerBody(SPEC_APPROVAL, ["approve"], ""), { ref: SPEC_APPROVAL.ref, choose: ["approve"] });
  assert.deepEqual(itemAnswerBody(SPEC_APPROVAL, ["revise"], "Drop E3."), {
    ref: SPEC_APPROVAL.ref,
    choose: ["revise"],
    text: "Drop E3.",
  });
  const asked = { ...SPEC_APPROVAL, form: "message" };
  assert.deepEqual(itemAnswerBody(asked, [], "retry"), { ref: SPEC_APPROVAL.ref, text: "retry" });
});

test("an item keeps its key across refreshes until Archon revises it", () => {
  assert.equal(itemKey({ ...SPEC_APPROVAL }), itemKey(SPEC_APPROVAL));
  assert.notEqual(itemKey({ ...SPEC_APPROVAL, revision: 2 }), itemKey(SPEC_APPROVAL));
  assert.notEqual(itemKey({ ...SPEC_APPROVAL, ref: "other" }), itemKey(SPEC_APPROVAL));
  assert.notEqual(itemKey(SPEC_APPROVAL, "Only the owner may answer."), itemKey(SPEC_APPROVAL));
});

test("Archon's refusal to take an answer is read by the item's ref", () => {
  const queue = { answerRefusals: { [SPEC_APPROVAL.ref]: "Only the owner may answer." } };
  assert.equal(itemRefusal(queue, SPEC_APPROVAL), "Only the owner may answer.");
  assert.equal(itemRefusal(queue, { ref: "other" }), null);
  assert.equal(itemRefusal({}, SPEC_APPROVAL), null);
});

test("every kind of item has a sentence", () => {
  assert.equal(itemText(SPEC_APPROVAL), SPEC_APPROVAL.message);
  assert.equal(itemText({ kind: "awaiting_response" }), "Waiting for an answer.");
  assert.match(itemText({ kind: "usage_limit", resetAt: "2026-12-03T15:00:00Z" }), /reset at 2026-12-03T15:00:00Z/);
  assert.match(itemText({ kind: "unreadable", reason: "bad_json" }), /bad_json/);
  assert.match(itemText({ kind: "owner_lost", observedStatus: "running" }), /last saw it running/);
  assert.match(
    itemText({ kind: "overdue_wait", deadline: "noon", waits: [{ event: "e", about: "CI on #4" }] }),
    /past noon for CI on #4/,
  );
  assert.equal(
    itemText({ kind: "stopped", stoppedIn: { outcome: "parked" }, summary: "Tests failed." }),
    "Stopped (parked): Tests failed.",
  );
  assert.match(
    itemText({ kind: "refused_start", start: { workflow: "pbi-build", itemKey: "#7", reason: "full" } }),
    /pbi-build for #7: full/,
  );
  assert.doesNotMatch(
    itemText({ kind: "refused_start", start: { workflow: "pbi-build", itemKey: null } }),
    /undefined/,
  );
  assert.doesNotMatch(itemText({ kind: "overdue_wait" }), /undefined/);
  assert.equal(
    itemText({ kind: "preparation_lost", start: { workflow: null, itemKey: null } }),
    "Archon began starting a run, and the process doing that went away before a run existed. " +
      "Nothing is running from that start.",
  );
  const lost = itemText({
    kind: "preparation_lost",
    project: { key: "o/r" },
    start: { workflow: "pbi-build-queue", itemKey: null, receiptId: "rcpt", bindingId: "r-build", ownerId: "own" },
  }).split("\n\n");
  assert.equal(
    lost[0],
    "Archon began starting pbi-build-queue in o/r (trigger r-build), and the process doing that went away " +
      "before a run existed. Nothing is running from that start.",
  );
  assert.equal(lost[2], "archon trigger recover-preparation rcpt r-build --owner own --yes");
  assert.match(itemText({ kind: "unreadable_start", start: { resource: "r", behind: 1 } }), /1 request behind/);
  assert.equal(itemText({ kind: "new_kind" }), "");
});

const STOP_NOTE = (issue) =>
  [
    `The refine queue's run ended after 0 steps on #${issue}.`,
    "(a) Reply \"retry\", and the workflow tries the issue again.\n(b) Fix what stopped it, then reply \"done\".",
  ].join("\n\n");

const asked = (runId, message, extra = {}) => ({
  ...SPEC_APPROVAL,
  ref: `${runId}:o`,
  form: "message",
  project: { key: "o/r" },
  run: { ...SPEC_APPROVAL.run, id: runId },
  message,
  ...extra,
});

test("questions with the same choices, up to their numbers, group together, biggest group first", () => {
  const items = [
    asked("r1", "Keep the old API?\n\n(a) Keep it.\n(b) Drop it."),
    asked("r2", STOP_NOTE(483)),
    asked("r3", "A question with no choices."),
    asked("r4", STOP_NOTE(481)),
    asked("r5", STOP_NOTE(12), { project: { key: "o/other" } }),
    asked("r6", STOP_NOTE(13), { run: { ...SPEC_APPROVAL.run, id: "r6", workflow: "pbi-refine" } }),
  ];
  assert.equal(questionGroupKey(items[1]), questionGroupKey(items[3]));
  assert.notEqual(questionGroupKey(items[1]), questionGroupKey(items[4]));
  assert.notEqual(questionGroupKey(items[1]), questionGroupKey(items[5]));
  assert.equal(questionGroupKey(items[2]), null);
  assert.equal(questionGroupKey(SPEC_APPROVAL), null);
  assert.equal(questionGroupKey({ ...items[1], kind: "awaiting_response" }), null);
  assert.deepEqual(
    questionGroups(items).map((group) => group.items.map((item) => itemRun(item).id)),
    [["r2", "r4"], ["r1"], ["r3"], ["r5"], ["r6"]],
  );
  // An item Archon will not take an answer to from here stands alone.
  const refusing = { answerRefusals: { [items[3].ref]: "Only the owner may answer." } };
  assert.deepEqual(
    questionGroups(items, refusing).map((group) => group.items.map((item) => itemRun(item).id)),
    [["r1"], ["r2"], ["r3"], ["r4"], ["r5"], ["r6"]],
  );
});

// The failed run Archon 0.18 listed on 2026-12-14, with its error cut short.
const FAILED_RUN = {
  kind: "run_failed",
  ref: "run-failed:334f544f-27ef-414f-8dc2-c45342fae754",
  project: { key: "TychoHenzen/write-off" },
  revision: 1,
  pausedAt: "2026-12-14T20:47:37.000Z",
  failedIn: { runId: "334f544f-27ef-414f-8dc2-c45342fae754", workflow: "worktree-cleanup" },
  failed: { error: "(exec_failed) Bash node 'cleanup' failed [exit 1]" },
  resumable: true,
};

test("a failed run names its run and says what failed", () => {
  assert.deepEqual(itemRun(FAILED_RUN), { id: "334f544f-27ef-414f-8dc2-c45342fae754", workflow: "worktree-cleanup" });
  assert.equal(itemText(FAILED_RUN), "worktree-cleanup failed: (exec_failed) Bash node 'cleanup' failed [exit 1]");
});

test("a kind the page has no words for still has Archon's own lines", () => {
  const item = { kind: "something_new", ref: "new:1" };
  const queue = { lines: { "new:1": ["a new thing happened", "", 3, "run: archon fix"] } };
  assert.equal(itemText(item), "");
  assert.deepEqual(itemLines(queue, item), ["a new thing happened", "run: archon fix"]);
  assert.deepEqual(itemLines({}, item), []);
});

test("a failed run's card says the cause BeeHAIve read, and Archon's line until then", () => {
  const archon = "worktree-cleanup failed: (exec_failed) Bash node 'cleanup' failed [exit 1]";
  assert.deepEqual(failedParts(FAILED_RUN, undefined), { text: archon, more: null });
  assert.deepEqual(failedParts(FAILED_RUN, { kind: "failed", headline: "" }), { text: archon, more: null });
  // A run someone resumed is no longer failed, so its old cause says nothing.
  assert.deepEqual(failedParts(FAILED_RUN, { kind: "active", headline: "x" }), { text: archon, more: null });
  const scope = {
    kind: "failed",
    headline: "gh's token may not change Project boards. To allow it, run: gh auth refresh -h github.com -s project",
    causeNode: "pick",
    causeDetail: "pick reads the whole Project: gh could not read what changed on GitHub",
    transient: false,
  };
  assert.deepEqual(failedParts(FAILED_RUN, scope), {
    text: `worktree-cleanup failed in pick: ${scope.headline}`,
    more: scope.causeDetail,
  });
  const network = { kind: "failed", headline: "GitHub could not be reached", causeNode: null, transient: true };
  assert.deepEqual(failedParts(FAILED_RUN, network), {
    text: "worktree-cleanup failed: GitHub could not be reached. Running it again later will likely work.",
    more: null,
  });
});

test("a failed run's cause is read once for each revision of its item", () => {
  const question = { kind: "attention", ref: "ask:1", run: { id: "r1" } };
  const causes = new Map();
  assert.deepEqual(failedToRead([question, FAILED_RUN], causes), ["334f544f-27ef-414f-8dc2-c45342fae754"]);
  causes.set(itemKey(FAILED_RUN), { kind: "failed", headline: "x" });
  assert.deepEqual(failedToRead([question, FAILED_RUN], causes), []);
  assert.deepEqual(failedToRead([{ ...FAILED_RUN, revision: 2 }], causes), ["334f544f-27ef-414f-8dc2-c45342fae754"]);
  assert.deepEqual(failedToRead(undefined, causes), []);
});
