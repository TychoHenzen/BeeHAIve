import assert from "node:assert/strict";
import { test } from "node:test";

import {
  openingRound,
  readableCondition,
  readDefinitions,
  runFlow,
  workflowsNeeded,
} from "../beehaiive/web/console/run-graph.js";

// Trimmed from a real pbi-build-queue run: a top level with a loop "steps"
// whose rounds run the included workflow pbi-step, and a nested loop
// "root__examples" inside round 1.
const STEP = { workflow: "pbi-step", includes: ["root"] };
const EXAMPLE = { workflow: "pbi-tdd-example", includes: ["root", "example"] };
const R1 = [{ groupId: "steps", iteration: 1 }];
const R2 = [{ groupId: "steps", iteration: 2 }];
const E1 = [...R1, { groupId: "root__examples", iteration: 1 }];

let order = 100;
function event(type, id, path, { kind = "exec", composed, ...data } = {}) {
  order += 1;
  const node = { id, kind, ...(composed ? { composed: { ...composed, nodeId: id.split("__").at(-1) } } : {}) };
  return {
    event_order: order,
    event_type: type,
    step_name: id,
    data: { node, invocation: { loopPath: path }, ...data },
  };
}
const step = (type, id, path, extra) => event(type, id, path, { composed: STEP, ...extra });

const EVENTS = [
  event("node_started", "preflight", []),
  event("node_completed", "preflight", [], { duration_ms: 5645 }),
  event("node_started", "pick", []),
  event("node_completed", "pick", []),
  event("node_started", "steps", [], { kind: "loop_group" }),
  step("node_started", "root__route", R1),
  step("node_completed", "root__route", R1),
  step("node_skipped", "root__refine", R1, {
    kind: "agent",
    reason: "when_condition",
    expr: "$root__pick.output.owner == 'refine'",
  }),
  step("node_started", "root__examples", R1, { kind: "loop_group" }),
  event("node_started", "example__tester", E1, { kind: "agent", composed: EXAMPLE }),
  event("node_completed", "example__tester", E1, {
    kind: "agent",
    composed: EXAMPLE,
    session_id: "a6d8c0c7",
    cost_usd: 0.37,
    num_turns: 12,
    model: "opus",
  }),
  step("node_completed", "root__examples", R1, { kind: "loop_group", cost_usd: 0.37 }),
  step("node_started", "root__resolve", R1, { kind: "agent" }),
  step("node_completed", "root__resolve", R1, { kind: "agent", session_id: "096585bb", cost_usd: 0.51 }),
  step("node_started", "root__route", R2),
  step("node_failed", "root__route", R2, {
    failure_kind: "exec_failed",
    error: "Bash node 'root__route' failed [exit 2]: no Status",
  }),
  event("node_failed", "steps", [], { kind: "loop_group", failure_kind: "child_failed" }),
];

const RUN = {
  workflow_name: "pbi-build-queue",
  nodes: [
    { node_id: "preflight", state: "completed" },
    { node_id: "pick", state: "completed" },
    { node_id: "steps", state: "failed" },
    { node_id: "steps.root__route", state: "failed" },
  ],
  loop_rounds: [
    {
      loop_group_path: R1,
      nodes: [
        { node_id: "steps.root__route", state: "completed", duration_ms: 86183 },
        { node_id: "steps.root__refine", state: "skipped" },
        { node_id: "steps.root__examples", state: "completed" },
        { node_id: "steps.root__resolve", state: "completed", duration_ms: 456417 },
      ],
    },
    { loop_group_path: E1, nodes: [{ node_id: "steps.root__examples.example__tester", state: "completed" }] },
    { loop_group_path: R2, nodes: [{ node_id: "steps.root__route", state: "failed" }] },
  ],
};

const DEFINITIONS = new Map([
  [
    "pbi-build-queue",
    {
      nodes: [
        { id: "preflight" },
        { id: "pick", depends_on: ["preflight"] },
        { id: "steps", depends_on: ["pick"], loop_group: { nodes: [{ id: "root", kind: "include" }] } },
      ],
    },
  ],
  [
    "pbi-step",
    {
      nodes: [
        { id: "route" },
        { id: "refine", depends_on: ["route"], when: "$route.output.owner == 'refine'" },
        { id: "examples", depends_on: ["route"], loop_group: { nodes: [{ id: "example", kind: "include" }] } },
        { id: "resolve", depends_on: ["route", "examples"] },
      ],
    },
  ],
  ["pbi-tdd-example", null],
]);

const cause = { node: "root__route", text: "no Status" };
const flow = runFlow(RUN, EVENTS, DEFINITIONS, { cause });
const ids = (f) => f.cards.map((c) => c.id);
const arrows = (f) => f.edges.map((e) => `${e.from}>${e.to}`);

test("the top level comes from the run's nodes and its arrows from the definition", () => {
  assert.deepEqual(ids(flow), ["preflight", "pick", "steps"]);
  assert.deepEqual(arrows(flow), ["preflight>pick", "pick>steps"]);
  assert.equal(flow.cards[0].durationMs, 5645);
});

test("each loop round is its own flow, matched to its events by loop path", () => {
  const loop = flow.cards[2];
  assert.equal(loop.kind, "loop_group");
  assert.deepEqual(loop.rounds.map((r) => [r.iteration, r.state]), [[1, "completed"], [2, "failed"]]);
  const first = loop.rounds[0].flow;
  assert.deepEqual(ids(first), ["root__route", "root__examples", "root__resolve"]);
  assert.deepEqual(arrows(first), ["root__route>root__examples", "root__examples>root__resolve"]);
  assert.deepEqual(first.cards.map((c) => c.name), ["route", "examples", "resolve"]);
  const resolve = first.cards[2];
  assert.deepEqual(
    [resolve.kind, resolve.sessionId, resolve.cost, resolve.durationMs],
    ["agent", "096585bb", 0.51, 456417],
  );
});

test("a branch not taken is labelled with the definition's condition", () => {
  const [stub] = flow.cards[2].rounds[0].flow.stubs;
  assert.deepEqual(stub, {
    parent: "root__route",
    rank: 0,
    branches: [{ when: "route.owner == 'refine'", names: ["refine"] }],
  });
});

test("a nested round finds its agent session, and a missing definition still draws the step", () => {
  const nested = flow.cards[2].rounds[0].flow.cards[1].rounds;
  assert.equal(nested.length, 1);
  const [tester] = nested[0].flow.cards;
  assert.deepEqual([tester.name, tester.sessionId, tester.turns, tester.model], ["tester", "a6d8c0c7", 12, "opus"]);
});

test("the failed step names the run's cause and the loop says a step inside failed", () => {
  const [route] = flow.cards[2].rounds[1].flow.cards;
  assert.deepEqual([route.state, route.error], ["failed", "no Status"]);
  assert.equal(flow.cards[2].error, "A step inside it failed");
});

test("a step still running is stopped once the run is over", () => {
  const run = { workflow_name: "w", nodes: [{ node_id: "a", state: "running" }] };
  assert.equal(runFlow(run, [], new Map(), { live: true }).cards[0].state, "running");
  assert.equal(runFlow(run, []).cards[0].state, "stopped");
});

test("without events or definitions the steps follow each other in run order", () => {
  const run = {
    nodes: [
      { node_id: "a", state: "completed" },
      { node_id: "b", state: "completed" },
      { node_id: "c", state: "skipped" },
    ],
  };
  const plain = runFlow(run, null);
  assert.deepEqual(arrows(plain), ["a>b"]);
  assert.equal(plain.hidden, 1);
  assert.deepEqual(runFlow(null, "?").cards, []);
  assert.deepEqual(runFlow({ nodes: [null, { node_id: 3 }], loop_rounds: "?" }, [null, {}]).cards, []);
});

test("the workflows to read are the run's own and every included one", () => {
  assert.deepEqual(workflowsNeeded(RUN, EVENTS), ["pbi-build-queue", "pbi-step", "pbi-tdd-example"]);
  assert.deepEqual(workflowsNeeded({}, null), []);
});

test("each definition is read once, a missing one stays missing, and a failed read is tried again", async () => {
  const run = { workflow_name: "top", working_path: "C:/repo", metadata: { workflow_source: { origin: "C:/home" } } };
  const events = ["gone", "flaky"].map((workflow) => ({ data: { node: { composed: { workflow } } } }));
  const asked = [];
  let down = true;
  const api = {
    async workflow(name, cwd) {
      asked.push(`${name} ${cwd}`);
      if (name === "gone") throw Object.assign(new Error("Workflow not found"), { status: 404 });
      if (name === "flaky" && down) throw Object.assign(new Error("Bad gateway"), { status: 502 });
      return { workflow: { name }, source: "project" };
    },
  };
  const definitions = new Map();
  await readDefinitions(api, definitions, run, events);
  assert.deepEqual(Object.fromEntries(definitions), { top: { name: "top" }, gone: null });
  down = false;
  await readDefinitions(api, definitions, run, events);
  assert.deepEqual(definitions.get("flaky"), { name: "flaky" });
  assert.deepEqual(asked, ["top C:/home", "gone C:/home", "flaky C:/home", "flaky C:/home"]);
  // A run with no workflow source reads from its own working folder.
  await readDefinitions(api, new Map(), { workflow_name: "top", working_path: "C:/repo" }, []);
  assert.equal(asked.at(-1), "top C:/repo");
});

test("a round adds up what its own steps cost, a loop's card counting once", () => {
  const [first, second] = flow.cards[2].rounds;
  assert.equal(first.cost, 0.37 + 0.51);
  assert.equal(second.cost, null);
});

test("a loop opens on the running round, else the last failure, else the last paid round", () => {
  const round = (iteration, state, cost = null) => ({ iteration, state, cost });
  const opened = (...rounds) => openingRound(rounds).iteration;
  assert.equal(opened(round(1, "completed", 1), round(2, "running"), round(3, "failed")), 2);
  assert.equal(opened(round(1, "failed"), round(2, "completed", 1), round(3, "completed")), 1);
  assert.equal(opened(round(1, "completed", 1), round(2, "completed", 0.5), round(3, "completed")), 2);
  assert.equal(opened(round(1, "completed"), round(2, "completed")), 2);
});

test("a condition reads without its output plumbing", () => {
  assert.equal(
    readableCondition("$pick.output.owner == 'refine' && $root__x.output.ok"),
    "pick.owner == 'refine' && root__x.ok",
  );
  assert.equal(readableCondition(undefined), "");
});
