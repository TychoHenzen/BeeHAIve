import assert from "node:assert/strict";
import { test } from "node:test";

import { sessionFlow } from "../beehaiive/web/console/session-flow.js";

const at = (seconds) => new Date(Date.UTC(2026, 11, 3, 4, 0, 0) + seconds * 1000).toISOString();
const step = (kind, name, detail, seconds, extra = {}) => ({
  id: `t${seconds}`,
  kind,
  name,
  detail,
  status: "done",
  started_at: at(seconds),
  duration_s: 1,
  error: null,
  child_agent_id: null,
  ...extra,
});
const tool = (name, detail, seconds, extra) => step("tool", name, detail, seconds, extra);
const agent = (detail, seconds, extra) => step("agent", "Agent", detail, seconds, extra);

// A session's steps as the sessions API returns them, over two prompts.
const STEPS = [
  step("prompt", "Prompt", "# Start a ticket\nRead the plan first.", 0),
  tool("Read", "C:\\work\\plan.md", 1),
  tool("Grep", "TODO", 2),
  tool("TodoWrite", "plan", 3),
  tool("Read", "src/a.py", 4),
  tool("Bash", "Run the tests", 5, { status: "failed", error: "\nexit 1\nFAILED test_a" }),
  tool("Bash", "Run the tests again", 7),
  agent("Review PR 4 (general-purpose)", 10, { child_agent_id: "a1", duration_s: 60 }),
  agent("Review PR 5 (general-purpose)", 11, { child_agent_id: "a2", status: "failed" }),
  tool("Edit", "C:/work/src/a.py", 80),
  tool("Edit", "C:/work/src/a.py", 81),
  tool("Write", "C:/work/src/b.py", 82),
  tool("mcp__github__get_issue", "Issue 4", 83),
  tool("Skill", "commit", 84),
  step("prompt", "Prompt", "Now push it", 100),
  tool("Bash", "Push the branch", 101, { status: "running", duration_s: 3 }),
];
const DETAIL = {
  status: "idle",
  result: "Pushed the branch.",
  step_count: 30,
  steps: STEPS,
  children: [{ agent_id: "a1", title: "Review PR 4", note: "I found no blocking defects." }],
};
const flow = sessionFlow(DETAIL, "sess");
const [first, second] = flow.turns;
const named = (turn) => turn.flow.cards.map((c) => [c.name, c.rank]);
const arrows = (turn) => turn.flow.edges.map((e) => `${e.from}>${e.to}`);

test("each prompt starts a turn, and the page knows how many steps it left out", () => {
  assert.deepEqual(flow.turns.map((t) => [t.iteration, t.state]), [[1, "completed"], [2, "running"]]);
  assert.deepEqual([flow.shown, flow.total], [STEPS.length, 30]);
});

test("steps of one sort in a row become one card, and plan keeping is left out", () => {
  assert.deepEqual(named(first), [
    ["Prompt", 0],
    ["Read 2 files, 1 search", 1],
    ["Ran 2 commands", 2],
    ["Review PR 4 (general-purpose)", 3],
    ["Review PR 5 (general-purpose)", 3],
    ["Changed 2 files", 4],
    ["github, 1 call", 5],
    ["Used a skill", 6],
  ]);
  const [prompt, read, run, , , edit, mcp, skill] = first.flow.cards;
  assert.deepEqual(prompt.lines, ["# Start a ticket Read the plan first."]);
  assert.deepEqual([read.lines, read.durationMs], [["plan.md", "TODO", "a.py"], 4000]);
  assert.deepEqual(
    [run.lines, run.state, run.error],
    [["Run the tests", "Run the tests again"], "completed", "1 of 2 failed: exit 1"],
  );
  assert.deepEqual([edit.kind, edit.lines], ["edit", ["a.py", "b.py"]]);
  assert.deepEqual([mcp.kind, mcp.lines, skill.lines], ["tool", ["get_issue: Issue 4"], ["commit"]]);
});

test("subagents launched together sit side by side and open their own flow", () => {
  const [, , , one, two] = first.flow.cards;
  assert.deepEqual(
    [one.kind, one.sessionId, one.agentId, one.state, one.durationMs, one.lines],
    ["agent", "sess", "a1", "completed", 60000, ["I found no blocking defects."]],
  );
  assert.deepEqual([two.agentId, two.state, two.lines], ["a2", "failed", []]);
  assert.deepEqual(arrows(first), ["s0>s1", "s1>s2", "s2>s3-0", "s2>s3-1", "s3-0>s4", "s3-1>s4", "s4>s5", "s5>s6"]);
});

test("more than three subagents at once fold into one card that links each of them", () => {
  const many = [0, 1, 2, 3].map((i) =>
    agent(`chunk ${i}`, i, { child_agent_id: `c${i}`, duration_s: 10, status: i === 2 ? "failed" : "done" }),
  );
  const [folded] = sessionFlow({ steps: many }, "s").turns[0].flow.cards;
  assert.deepEqual(
    [folded.name, folded.state, folded.error, folded.durationMs],
    ["Ran 4 subagents side by side", "completed", "1 of 4 failed", 13000],
  );
  assert.deepEqual(folded.lines[0], { text: "chunk 0", sessionId: "s", agentId: "c0" });
  assert.equal(first.flow.cards[0].durationMs, null);
});

test("a subagent started after the last one ended follows it, however soon", () => {
  const steps = [
    agent("one", 0, { duration_s: 2 }),
    agent("two", 3),
    agent("three", 30, { duration_s: 60 }),
    agent("four", 70),
  ];
  assert.deepEqual(named(sessionFlow({ steps }, "s").turns[0]), [["one", 0], ["two", 1], ["three", 2], ["four", 2]]);
});

test("the last turn ends with the reply, unless the agent is still working", () => {
  assert.deepEqual(named(second), [["Prompt", 0], ["Ran 1 command", 1], ["Last reply", 2]]);
  assert.deepEqual(second.flow.cards[2].lines, ["Pushed the branch."]);
  assert.equal(second.flow.cards[1].state, "running");
  const working = sessionFlow({ ...DETAIL, status: "working" }, "sess");
  assert.deepEqual(named(working.turns[1]).at(-1), ["Ran 1 command", 1]);
});

test("steps cut off before their prompt still form a turn, and odd shapes draw nothing", () => {
  const cut = sessionFlow({ steps: [tool("Read", "a.md", 0), null, step("prompt", "Prompt", "next", 5)] }, "s");
  assert.deepEqual(cut.turns.map(named), [[["Read 1 file", 0]], [["Prompt", 0]]]);
  assert.deepEqual(sessionFlow(null, "s"), { turns: [], shown: 0, total: 0 });
  assert.deepEqual(sessionFlow({ steps: "?", children: "?" }, "s").turns, []);
  const plain = sessionFlow({ steps: [tool("Frobnicate", "Frobnicate", 0), tool("Frobnicate", "x", 1)] }, "s");
  assert.deepEqual(plain.turns[0].flow.cards.map((c) => [c.name, c.lines]), [["Frobnicate, 2 calls", ["x"]]]);
});

test("a turn keeps its number while the oldest steps fall out of the window", () => {
  const steps = [tool("Read", "a.md", 0), step("prompt", "Prompt", "next", 5), tool("Bash", "ls", 6)];
  const numbers = (detail) => sessionFlow(detail, "s").turns.map((t) => t.iteration);
  // Three prompts fell out: the leading steps finish the third turn.
  assert.deepEqual(numbers({ steps, prompts_before: 3 }), [3, 4]);
  assert.deepEqual(numbers({ steps, prompts_before: 0 }), [1, 2]);
  assert.deepEqual(numbers({ steps: steps.slice(1), prompts_before: 3 }), [4]);
  assert.deepEqual(numbers({ steps, prompts_before: "3" }), [1, 2]);
});
