import assert from "node:assert/strict";
import { test } from "node:test";

import {
  answerBody,
  answerReady,
  attentionText,
  collectSuppliedInputs,
  eventLine,
  expectedGate,
  HEADLINE_LIMIT,
  githubUrl,
  gateDecisions,
  isLive,
  missingRequiredInputs,
  needsPerson,
  pauseKey,
  pipelineCounts,
  questionGroupKey,
  questionGroups,
  questionParts,
  queueProblems,
  reasonHead,
  runActions,
  runTone,
  secondsBetween,
  stuckGroups,
  toIso,
  workflowInputs,
  writesAnswer,
} from "../beehaiive/web/console/model.js";

test("toIso reads Archon's zone-less times as UTC", () => {
  assert.equal(toIso("2026-11-22 14:54:47"), "2026-11-22T14:54:47Z");
  assert.equal(toIso("2026-11-22 14:54:47.123"), "2026-11-22T14:54:47.123Z");
  assert.equal(toIso("2026-11-22T14:54:47.000Z"), "2026-11-22T14:54:47.000Z");
  assert.equal(toIso(""), null);
  assert.equal(toIso(null), null);
});

test("secondsBetween measures to now while a run is open", () => {
  const start = "2026-11-22 10:00:00";
  assert.equal(secondsBetween(start, "2026-11-22 10:01:30", 0), 90);
  assert.equal(secondsBetween(start, null, Date.parse("2026-11-22T10:00:10Z")), 10);
  assert.equal(secondsBetween("nonsense", null, 0), null);
  assert.equal(secondsBetween(start, "nonsense", 0), null);
  assert.equal(secondsBetween(start, "2026-11-22 09:00:00", 0), 0);
});

test("runTone shows a finished run with a bad outcome by its outcome", () => {
  assert.equal(runTone({ status: "running" }), "running");
  assert.equal(runTone({ status: "completed", outcome: "succeeded" }), "completed");
  assert.equal(runTone({ status: "completed", outcome: "failed" }), "failed");
  assert.equal(runTone({ status: "completed", outcome: "cancelled" }), "cancelled");
  assert.equal(runTone(null), "unknown");
  assert.equal(isLive({ status: "paused" }), true);
  assert.equal(isLive({ status: "failed" }), false);
});

test("runActions mirrors what the CLI allows", () => {
  for (const status of ["running", "pending", "paused"]) {
    assert.deepEqual(runActions({ status }), ["cancel", "abandon"]);
  }
  assert.deepEqual(runActions({ status: "failed" }), ["resume"]);
  assert.deepEqual(runActions({ status: "completed" }), []);
});

test("a pause key changes from one approval gate to the next", () => {
  const gate = { kind: "awaiting_response" };
  const first = pauseKey(gate, { nodeId: "review", pauseId: "p1" });
  // The same gate, refreshed, keeps its key, so a half-typed answer survives.
  assert.equal(pauseKey({ ...gate }, { nodeId: "review", pauseId: "p1" }), first);
  assert.notEqual(pauseKey(gate, { nodeId: "approve", pauseId: "p2" }), first);
  assert.notEqual(pauseKey(gate, { nodeId: "review", pauseId: "p3" }), first);
  // A queue item has no approval metadata, so its node and pause time tell gates apart.
  const queued = (node, pausedAt) => pauseKey({ ...gate, node, pausedAt });
  assert.equal(queued("review", "t1"), queued("review", "t1"));
  assert.notEqual(queued("review", "t1"), queued("approve", "t2"));
  assert.equal(pauseKey({ kind: "usage_limit" }), null);
});

test("only some pauses need a person, and each has a sentence", () => {
  assert.equal(needsPerson({ kind: "attention" }), true);
  assert.equal(needsPerson({ kind: "usage_limit" }), false);
  assert.equal(needsPerson(null), false);
  assert.equal(attentionText({ kind: "attention", message: "Pick one" }), "Pick one");
  assert.equal(attentionText({ kind: "awaiting_response" }), "Waiting for an answer.");
  assert.equal(attentionText({ kind: "stalled_tool_calls", calls: [{}] }), "1 tool call stopped making progress.");
  assert.equal(attentionText({ kind: "stalled_tool_calls", calls: [{}, {}] }), "2 tool calls stopped making progress.");
  assert.match(attentionText({ kind: "usage_limit", resumeAt: "noon" }), /at noon/);
  assert.equal(attentionText({ kind: "usage_limit" }), "Waiting for the usage limit to reset.");
  assert.equal(attentionText({ kind: "blocked_on_child" }), "Waiting on a child run.");
  assert.equal(attentionText({ kind: "blocked_on_children", childRunIds: ["a", "b"] }), "Waiting on 2 child runs.");
  assert.match(attentionText({ kind: "unreadable", reason: "bad json" }), /bad json/);
  assert.equal(attentionText({ kind: "terminal", status: "failed" }), "Ended failed.");
  assert.equal(attentionText({ kind: "other" }), "");
  assert.equal(attentionText(null), "");
});

test("a gate offers its declared decisions, or approve and reject", () => {
  assert.deepEqual(gateDecisions({ decisions: [{ id: "ship", description: "merge it" }, { nope: 1 }] }), [
    { id: "ship", label: "ship", does: "merge it" },
  ]);
  assert.deepEqual(
    gateDecisions(null).map((d) => d.id),
    ["approve", "reject"],
  );
  assert.deepEqual(expectedGate({ nodeId: "n1", pauseId: "p1" }), { nodeId: "n1", pauseId: "p1" });
  assert.equal(expectedGate({ nodeId: "n1" }), "n1");
  assert.equal(expectedGate({}), undefined);
});

test("answers carry the occurrence and only what the form takes", () => {
  const select = { form: "select", occurrence: 3 };
  assert.deepEqual(answerBody(select, ["a"], "  "), { occurrence: 3, choose: ["a"] });
  assert.deepEqual(answerBody({ form: "message", occurrence: 1 }, [], "hi"), { occurrence: 1, text: "hi" });
  assert.equal(answerReady(select, [], ""), false);
  assert.equal(answerReady(select, ["a"], ""), true);
  assert.equal(answerReady({ form: "multi_select" }, ["a", "b"], ""), true);
  assert.equal(answerReady({ form: "message" }, [], " "), false);
  assert.equal(answerReady({ form: "unknown" }, ["a"], "x"), false);
});

test("workflow inputs keep declaration order and leave untouched fields out", () => {
  const declared = workflowInputs({
    inputs: { issue: { required: true, description: "Which issue" }, branch: { default: "main" }, odd: null },
  });
  assert.deepEqual(
    declared.map((i) => [i.name, i.required, i.default]),
    [
      ["issue", true, null],
      ["branch", false, "main"],
      ["odd", false, null],
    ],
  );
  assert.deepEqual(workflowInputs({}), []);
  assert.deepEqual(missingRequiredInputs(declared, { issue: "  " }), ["issue"]);
  assert.deepEqual(collectSuppliedInputs(declared, { issue: "42", branch: "" }), { issue: "42" });
});

test("eventLine names the event, its step and the reason", () => {
  assert.equal(eventLine({ event_type: "node_failed", step_name: "build", data: { error: "boom" } }), "node failed - build: boom");
  assert.equal(eventLine({ event_type: "workflow_started" }), "workflow started");
  assert.equal(eventLine({}), "event");
  assert.equal(eventLine({ event_type: "x", data: { message: "m".repeat(300) } }).length, "x: ".length + 200);
});

test("pipelineCounts names each nonzero state, stuck first", () => {
  assert.equal(pipelineCounts({ stuck: 48, asking: 0, working: 1, queued: 1, done: 6 }), "48 stuck, 1 working, 1 queued, 6 done");
  assert.equal(pipelineCounts({ stuck: 0, asking: 0, working: 0, queued: 0, done: 0 }), "No open issues.");
  assert.equal(pipelineCounts(undefined), "No open issues.");
});

test("queueProblems keeps the queues that cannot run", () => {
  const queues = ["working", "stalled", "idle", "blocked", "silent", "missing"].map((state) => ({ queue: state, state }));
  assert.deepEqual(
    queueProblems(queues).map((queue) => queue.state),
    ["stalled", "blocked", "silent", "missing"],
  );
  assert.deepEqual(queueProblems(undefined), []);
});

test("stuckGroups shares one entry per reason, the largest first", () => {
  const row = (issue, state, detail) => ({ issue, state, detail });
  const groups = stuckGroups([
    row(477, "stuck", "parked, and nothing is asking you: which format?"),
    row(502, "stuck", "the refine queue cannot run"),
    row(503, "stuck", "the refine queue cannot run"),
    row(491, "working", "run cb2356da took it"),
    row(452, "stuck", "the refine queue cannot run"),
  ]);
  assert.deepEqual(
    groups.map((group) => [group.detail, group.rows.map((r) => r.issue)]),
    [
      ["the refine queue cannot run", [502, 503, 452]],
      ["parked, and nothing is asking you: which format?", [477]],
    ],
  );
});

test("githubUrl links an issue or a pull request", () => {
  assert.equal(githubUrl("o/repo", "issue", 7), "https://github.com/o/repo/issues/7");
  assert.equal(githubUrl("o/repo", "pull", 8), "https://github.com/o/repo/pull/8");
});

test("reasonHead cuts a long reason at a word and leaves a short one whole", () => {
  assert.equal(reasonHead("short reason"), null);
  assert.equal(reasonHead("alpha beta gamma delta", 12), "alpha beta...");
  assert.equal(reasonHead("x".repeat(30), 12), `${"x".repeat(12)}...`);
});

// The shape the pbi resolver writes: what is stuck, what was tried, the
// lettered choices, and the one it recommends.
const RESOLVER_QUESTION = [
  "Issue #546 is stuck. It asks to fix the quality scanner, which lives in another repository.",
  "The workflow sent it back to refinement twice, and the stop came back each time.",
  "(a) Reply \"keep\", and the workflow keeps the old API.\n(b) Reply \"drop\", and the workflow removes it.\n(c) Reply with how the workflow should go on instead.",
  "I recommend (b): nothing calls the old API any more.",
].join("\n\n");

// The shape the workflow's own stop note has: no recommendation.
const STOP_NOTE = (issue) =>
  [
    `The refine queue's run ended after 0 steps on #${issue}.`,
    "(a) Reply \"retry\", and the workflow tries the issue again.\n(b) Fix what stopped it, then reply \"done\".\n(c) Reply with how the workflow should go on instead.",
  ].join("\n\n");

test("questionParts splits a resolver question into headline, details, choices and recommendation", () => {
  const parts = questionParts(RESOLVER_QUESTION);
  assert.equal(parts.headline, "Issue #546 is stuck. It asks to fix the quality scanner, which lives in another repository.");
  assert.equal(parts.more, "The workflow sent it back to refinement twice, and the stop came back each time.");
  assert.deepEqual(
    parts.choices.map(({ key, says }) => [key, says]),
    [
      ["a", "Reply \"keep\", and the workflow keeps the old API."],
      ["b", "Reply \"drop\", and the workflow removes it."],
      ["c", "Reply with how the workflow should go on instead."],
    ],
  );
  assert.equal(parts.choices[1].line, "(b) Reply \"drop\", and the workflow removes it.");
  assert.equal(parts.recommended, "b");
  assert.equal(parts.why, "I recommend (b): nothing calls the old API any more.");
});

test("questionParts reads no choices that skip a letter, stand alone, or belong to a declared form", () => {
  assert.deepEqual(questionParts("Pick one.\n\n(a) Keep it.\n(c) Drop it.").choices, []);
  assert.deepEqual(questionParts("Pick one.\n\n(a) Keep it.").choices, []);
  const declared = questionParts(RESOLVER_QUESTION, { lettered: false });
  assert.deepEqual(declared.choices, []);
  assert.equal(declared.recommended, null);
  assert.match(declared.more, /\(a\) Reply "keep"/u);
  assert.equal(questionParts(STOP_NOTE(483)).recommended, null);
  assert.equal(questionParts("I recommend (z), which is no choice.\n\n(a) x\n(b) y").recommended, null);
});

test("questionParts cuts a long opening at a sentence, or at a word, and keeps the rest under details", () => {
  const sentence = `${"word ".repeat(40).trim()}. ${"more ".repeat(60).trim()}`;
  const atSentence = questionParts(sentence);
  assert.equal(atSentence.headline, `${"word ".repeat(40).trim()}.`);
  assert.equal(atSentence.more, "more ".repeat(60).trim());
  const run = "x".repeat(20) + " y".repeat(400);
  const atWord = questionParts(run);
  assert.ok(atWord.headline.length <= HEADLINE_LIMIT + 4);
  assert.match(atWord.headline, / \.\.\.$/u);
  assert.match(atWord.more, /^\.\.\. y/u);
  assert.equal(questionParts("").headline, "");
  assert.equal(questionParts("Short.\r\n\r\nSecond.").more, "Second.");
});

test("writesAnswer marks a choice that needs the owner's own words", () => {
  const [retry, done, how] = questionParts(STOP_NOTE(1)).choices;
  assert.equal(writesAnswer(retry), false);
  assert.equal(writesAnswer(done), false);
  assert.equal(writesAnswer(how), true);
  assert.equal(writesAnswer({ says: "Tell the workflow which test to keep." }), true);
});

const asked = (runId, message, extra = {}) => ({
  runId,
  kind: "attention",
  form: "message",
  workflow: "pbi-ask",
  project: { key: "o/r" },
  message,
  ...extra,
});

test("questions with the same choices, up to their numbers, group together, biggest group first", () => {
  const items = [
    asked("r1", RESOLVER_QUESTION),
    asked("r2", STOP_NOTE(483)),
    asked("r3", "A question with no choices."),
    asked("r4", STOP_NOTE(481)),
    asked("r5", STOP_NOTE(12), { project: { key: "o/other" } }),
  ];
  assert.equal(questionGroupKey(items[1]), questionGroupKey(items[3]));
  assert.notEqual(questionGroupKey(items[1]), questionGroupKey(items[4]));
  assert.equal(questionGroupKey(items[2]), null);
  assert.equal(questionGroupKey({ ...items[1], form: "select" }), null);
  assert.equal(questionGroupKey({ ...items[1], kind: "awaiting_response" }), null);
  assert.deepEqual(
    questionGroups(items).map((group) => group.items.map((item) => item.runId)),
    [["r2", "r4"], ["r1"], ["r3"], ["r5"]],
  );
  assert.deepEqual(questionGroups([items[2], { ...items[2], runId: "r6" }]).length, 2);
});
