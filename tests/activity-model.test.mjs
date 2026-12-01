import assert from "node:assert/strict";
import { test } from "node:test";

import {
  activityCursor,
  activityEntries,
  agentNodes,
  eventLine,
  mergeActivity,
  toolDetail,
  toolOutput,
} from "../beehaiive/web/console/activity-model.js";

test("eventLine names the event, its step and the reason", () => {
  assert.equal(eventLine({ event_type: "node_failed", step_name: "build", data: { error: "boom" } }), "node failed - build: boom");
  assert.equal(eventLine({ event_type: "workflow_started" }), "workflow started");
  assert.equal(eventLine({}), "event");
  assert.equal(eventLine({ event_type: "x", data: { message: "m".repeat(300) } }).length, "x: ".length + 200);
});

// Provider event records in the shape Archon 0.14 serves them, trimmed from a
// pbi-refine-queue run's refine node.
const record = (seq, event, attemptId = "a1") => ({ runId: "r", stepName: "steps.root__refine", attemptId, seq, observedAt: "", event });
const quiet = { type: "heartbeat" };

test("agentNodes lists the agent nodes newest first from their start events", () => {
  const event = (order, type, step, kind) => ({ event_order: order, event_type: type, step_name: step, data: kind ? { node: { kind } } : {} });
  const events = [
    event(6, "node_started", "steps.root__finish", "agent"),
    event(1, "node_started", "steps.root__route", "exec"),
    event(2, "node_completed", "steps.root__route", "exec"),
    event(3, "node_started", "steps.root__refine", "agent"),
    event(4, "node_skipped", "steps.root__start"),
    event(5, "node_completed", "steps.root__refine", "agent"),
  ];
  assert.deepEqual(agentNodes(events, true), [
    { step: "steps.root__finish", state: "running" },
    { step: "steps.root__refine", state: "completed" },
  ]);
  assert.equal(agentNodes(events, false)[0].state, "stopped");
  assert.deepEqual(agentNodes(undefined, true), []);
});

test("activityEntries joins chunks and pairs each tool call with its result and subtasks", () => {
  const records = [
    record(0, { type: "state_update", state: "running" }),
    record(1, { type: "agent_message_chunk", text: "I'll start by reading " }),
    record(2, { type: "agent_message_chunk", text: "the stage rules." }),
    record(3, { type: "tool_call", toolCallId: "t1", name: "Bash", rawInput: { command: "gh issue view 452\n  --json body", description: "Read it" } }),
    record(4, quiet),
    record(5, { type: "subtask", taskId: "k1", status: "started", description: "Check linked PRs", parentToolCallId: "t1" }),
    record(6, { type: "tool_call_update", toolCallId: "t1", status: "completed", output: JSON.stringify({ stdout: "body", stderr: "warn" }) }),
    record(7, { type: "subtask", taskId: "k1", status: "completed", description: "Check linked PRs", parentToolCallId: "t1" }),
    record(8, { type: "agent_thought_chunk", text: "Entries 2 and 3 are fixed." }),
    record(9, { type: "tool_call", toolCallId: "t2", name: "Grep", rawInput: { pattern: "select-next", path: "src" } }),
  ];
  assert.deepEqual(activityEntries(records), [
    { key: "m:a1:1", kind: "message", text: "I'll start by reading the stage rules." },
    {
      key: "t:t1",
      kind: "tool",
      name: "Bash",
      detail: "gh issue view 452 --json body",
      status: "completed",
      output: "body\nwarn",
      subtasks: [{ key: "s:k1", kind: "note", text: "Check linked PRs (completed)" }],
    },
    { key: "m:a1:8", kind: "thought", text: "Entries 2 and 3 are fixed." },
    { key: "t:t2", kind: "tool", name: "Grep", detail: "select-next in src", status: "running", output: "", subtasks: [] },
  ]);
});

test("a node a loop ran twice shows each pass as an attempt", () => {
  const records = [record(0, { type: "agent_message_chunk", text: "one" }, "a1"), record(0, { type: "agent_message_chunk", text: "two" }, "a2")];
  assert.deepEqual(
    activityEntries(records).map(({ key, kind }) => `${kind} ${key}`),
    ["attempt a:a1", "message m:a1:0", "attempt a:a2", "message m:a2:0"],
  );
});

test("the next fetch starts before a missing event, and merging drops what is already held", () => {
  const held = [record(0, quiet), record(1, quiet), record(0, quiet, "a2"), record(1, quiet, "a2"), record(3, quiet, "a2")];
  assert.deepEqual(activityCursor(held), { attemptId: "a2", seq: 1 });
  assert.equal(activityCursor([]), null);
  assert.equal(activityCursor([record(2, quiet)]), null);
  const merged = mergeActivity(held, [record(2, quiet, "a2"), record(3, quiet, "a2"), record(0, quiet, "a3")]);
  assert.deepEqual(
    merged.map(({ attemptId, seq }) => `${attemptId}:${seq}`),
    ["a1:0", "a1:1", "a2:0", "a2:1", "a2:2", "a2:3", "a3:0"],
  );
  assert.deepEqual(activityCursor(merged), { attemptId: "a3", seq: 0 });
});

test("a tool call reads as what it works on, and shell output as its text", () => {
  assert.equal(toolDetail({ file_path: "C:\src\stage-rules.md" }), "C:\src\stage-rules.md");
  assert.equal(toolDetail({ skill: "dod-guard:refine-backlog-item", args: "452" }), "dod-guard:refine-backlog-item");
  assert.equal(toolDetail({ answer: 42 }), '{"answer":42}');
  assert.equal(toolDetail(null), "");
  assert.equal(toolDetail({ command: "x".repeat(300) }).length, 200);
  assert.equal(toolDetail({ command: 'cd "C:/work tree" && gh issue view 452' }), "gh issue view 452");
  assert.equal(toolDetail({ command: "cd src && node --test" }), "node --test");
  assert.equal(toolOutput("Structured output provided successfully"), "Structured output provided successfully");
  assert.equal(toolOutput(JSON.stringify({ stdout: "", stderr: "boom" })), "boom");
  assert.equal(toolOutput(JSON.stringify({ type: "text", file: { filePath: "a.md", content: "# A" } })), "# A");
  assert.equal(toolOutput(JSON.stringify({ mode: "files_with_matches", content: "", filenames: ["a.js", "b.js"] })), "a.js\nb.js");
  assert.equal(toolOutput(JSON.stringify({ mode: "content", content: "a.js:3: hit", filenames: [] })), "a.js:3: hit");
  assert.equal(toolOutput("[1, 2]"), "[1, 2]");
  assert.equal(toolOutput({ ok: true }), '{\n  "ok": true\n}');
  assert.equal(toolOutput(undefined), "");
});
