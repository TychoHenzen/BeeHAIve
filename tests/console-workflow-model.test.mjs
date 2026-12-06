import assert from "node:assert/strict";
import { test } from "node:test";

import {
  decisionsOf,
  everyNode,
  filesOf,
  hiddenBy,
  issuesByNode,
  lanesOf,
  layoutWorkflow,
  readableCondition,
  readersOf,
  testsIn,
} from "../beehaiive/web/console/workflow-model.js";
import {
  firstSentence,
  joined,
  KIND_LABELS,
  paragraphs,
  whatLine,
  workflowHref,
} from "../beehaiive/web/console/workflow-text.js";

// One node as GET /api/archon/workflows/<name> gives it, with only what the model reads.
const node = (id, dependsOn = [], when = "", extra = {}) => ({ id, dependsOn, when, ...extra });
const ids = (set) => [...set].sort();
const arrows = (layout) => layout.edges.map((e) => `${e.from}>${e.to}`);
// Each cell as "row:column ids".
const cellsOf = (layout) => layout.cells.map((c) => `${c.row}:${c.column} ${c.nodes.map((n) => n.id).join("+")}`);

// A decision on pick.owner: two lanes of two nodes each, joined again by close.
const BRANCHES = [
  node("pick"),
  node("refine", ["pick"], "$pick.output.owner == 'refine'"),
  node("start", ["pick"], "$pick.output.owner == 'start'"),
  node("refine-2", ["refine"]),
  node("start-2", ["start"]),
  node("close", ["refine-2", "start-2"]),
];

test("testsIn finds each equality and inequality test of a node's output field", () => {
  assert.deepEqual(testsIn("$pick.output.owner == 'refine' && $pick-one.output.verdict!=''"), [
    { source: "pick", field: "owner", op: "==", value: "refine" },
    { source: "pick-one", field: "verdict", op: "!=", value: "" },
  ]);
  // A whole output, an input and no condition at all hold no test.
  assert.deepEqual(testsIn("$pick.output == 'x' || $INPUTS.issue == '1'"), []);
  assert.deepEqual(testsIn(""), []);
  assert.deepEqual(testsIn(undefined), []);
  assert.deepEqual(testsIn(null), []);
});

test("readableCondition says an empty value is empty or set", () => {
  assert.equal(readableCondition("$pick.output.flow == ''"), "pick.flow is empty");
  assert.equal(readableCondition("$pick.output.flow != ''"), "pick.flow is set");
});

test("readableCondition reads && as and, || as or, and names outputs without the $", () => {
  assert.equal(
    readableCondition("$pick.output.owner == 'refine' && $pick.output.flow != ''"),
    "pick.owner is refine and pick.flow is set",
  );
  assert.equal(
    readableCondition("$a.output.x != 'no'||$b.output || $c.output.count"),
    "a.x is not no or b's output or c.count",
  );
  assert.equal(readableCondition(""), "");
  assert.equal(readableCondition(undefined), "");
});

test("lanesOf puts each branch of a decision in its own lane and rejoins at a node waiting on both", () => {
  const rank = new Map([
    ["pick", 0],
    ["refine", 1],
    ["start", 1],
    ["refine-2", 2],
    ["start-2", 2],
    ["close", 3],
  ]);
  assert.deepEqual(Object.fromEntries(lanesOf(BRANCHES, rank)), {
    pick: "",
    refine: "pick.owner = refine",
    start: "pick.owner = start",
    "refine-2": "pick.owner = refine",
    "start-2": "pick.owner = start",
    close: "",
  });
});

test("lanesOf follows a tested node into its lane, and != or a lane with the main line stays main", () => {
  // Listed out of order: lanesOf works in rank order, so b's lane is known when c tests b.
  const nodes = [
    node("c", ["a"], "$b.output.ok == 'yes'"),
    node("a"),
    node("b", ["a"], "$a.output.x == 'y'"),
    node("d", ["a"], "$a.output.x != 'y'"),
    node("e", ["b", "a"]),
  ];
  const rank = new Map([
    ["a", 0],
    ["b", 1],
    ["d", 1],
    ["c", 2],
    ["e", 2],
  ]);
  assert.deepEqual(Object.fromEntries(lanesOf(nodes, rank)), {
    a: "",
    b: "a.x = y",
    d: "",
    c: "a.x = y",
    e: "",
  });
});

test("layoutWorkflow places lanes that share rows in different columns, each opened by its condition", () => {
  const layout = layoutWorkflow(BRANCHES);
  assert.deepEqual(cellsOf(layout), [
    "0:0 pick",
    "1:1 refine",
    "1:2 start",
    "2:1 refine-2",
    "2:2 start-2",
    "3:0 close",
  ]);
  assert.deepEqual(
    layout.cells.map((c) => [c.lane, c.opens]),
    [
      ["", ""],
      ["pick.owner = refine", "pick.owner = refine"],
      ["pick.owner = start", "pick.owner = start"],
      ["pick.owner = refine", ""],
      ["pick.owner = start", ""],
      ["", ""],
    ],
  );
  assert.equal(layout.rows, 4);
  assert.equal(layout.columns, 3);
  assert.deepEqual(arrows(layout), [
    "pick>refine",
    "pick>start",
    "refine>refine-2",
    "start>start-2",
    "refine-2>close",
    "start-2>close",
  ]);
});

test("layoutWorkflow lets lanes on different rows share a column", () => {
  const layout = layoutWorkflow([
    node("a"),
    node("b", ["a"], "$a.output.x == 'y'"),
    node("join", ["b", "a"]),
    node("e", ["join"], "$join.output.z == 'w'"),
  ]);
  assert.deepEqual(cellsOf(layout), ["0:0 a", "1:1 b", "2:0 join", "3:1 e"]);
  assert.deepEqual(
    layout.cells.filter((c) => c.opens).map((c) => c.opens),
    ["a.x = y", "join.z = w"],
  );
  assert.equal(layout.columns, 2);
});

test("layoutWorkflow puts nodes of one lane and row in one cell", () => {
  const layout = layoutWorkflow([node("a"), node("b", ["a"]), node("c", ["a"])]);
  assert.deepEqual(cellsOf(layout), ["0:0 a", "1:0 b+c"]);
  assert.equal(layout.columns, 1);
});

test("layoutWorkflow leaves hidden nodes out of the cells and draws arrows through them", () => {
  const layout = layoutWorkflow(BRANCHES, new Set(["start", "start-2"]));
  const shown = layout.cells.flatMap((c) => c.nodes.map((n) => n.id));
  assert.deepEqual(shown, ["pick", "refine", "refine-2", "close"]);
  assert.deepEqual(arrows(layout), ["pick>refine", "refine>refine-2", "refine-2>close"]);
  assert.equal(layout.columns, 2);
});

test("layoutWorkflow of no nodes is an empty grid of one column", () => {
  assert.deepEqual(layoutWorkflow([]), { cells: [], edges: [], rows: 0, columns: 1 });
});

test("everyNode lists each node before the nodes inside it, depth first", () => {
  const nodes = [
    node("a", [], "", { children: [node("a1", [], "", { children: [node("a1x")] }), node("a2")] }),
    node("b"),
  ];
  assert.deepEqual(
    everyNode(nodes).map((n) => n.id),
    ["a", "a1", "a1x", "a2", "b"],
  );
});

test("decisionsOf offers each tested field with the values its tests and its enum allow", () => {
  const nodes = [
    node("pick", [], "", {
      produces: [
        { field: "owner", enum: ["start", "refine", "skip"] },
        { field: "size", enum: [1, 2] },
      ],
    }),
    node("refine", ["pick"], "$pick.output.owner == 'refine'"),
    // A loop's own nodes count too.
    node("loop", ["pick"], "", { children: [node("round", [], "$pick.output.owner == 'later'")] }),
    node("assess", ["pick"], "$route.output.action == 'assess'"),
    node("build", ["pick"], "$route.output.action != 'build'"),
    node("big", ["pick"], "$pick.output.size != ''"),
  ];
  assert.deepEqual(decisionsOf(nodes), [
    { key: "pick.owner", values: ["later", "refine", "skip", "start"] },
    { key: "route.action", values: ["assess", "build"] },
    { key: "pick.size", values: ["1", "2"] },
  ]);
});

test("decisionsOf drops a field that has only one value to choose", () => {
  const nodes = [
    node("pick", [], "", { produces: [{ field: "ready", enum: ["yes"] }] }),
    node("go", ["pick"], "$pick.output.ready == 'yes'"),
    // An empty value is no choice of its own.
    node("note", ["pick"], "$pick.output.note == '' && $pick.output.note == 'x'"),
    node("flag", ["pick"], "$pick.output.flag != ''"),
  ];
  assert.deepEqual(decisionsOf(nodes), []);
});

// pick decides who goes next; each other node shows one hiding rule.
const SCENARIO = [
  node("pick"),
  node("refine", ["pick"], "$pick.output.owner == 'refine'"),
  node("start", ["pick"], "$pick.output.owner == 'start'"),
  node("not-refine", ["pick"], "$pick.output.owner != 'refine'"),
  node("start-2", ["start"]),
  node("close", ["refine", "start"]),
];

test("hiddenBy hides nothing until a choice is made", () => {
  assert.deepEqual(ids(hiddenBy(SCENARIO, {})), []);
});

test("hiddenBy hides a node whose condition cannot hold, and one whose every dependency is hidden", () => {
  // close waits on refine as well as start, so it still shows.
  assert.deepEqual(ids(hiddenBy(SCENARIO, { "pick.owner": "refine" })), ["not-refine", "start", "start-2"]);
  assert.deepEqual(ids(hiddenBy(SCENARIO, { "pick.owner": "start" })), ["refine"]);
});

test("hiddenBy hides a node listed before the dependency that hides it", () => {
  const nodes = [node("after", ["start"]), ...SCENARIO];
  assert.deepEqual(ids(hiddenBy(nodes, { "pick.owner": "refine" })), ["after", "not-refine", "start", "start-2"]);
});

test("hiddenBy reads a hidden node's output field as empty", () => {
  const nodes = [
    node("pick"),
    node("start", ["pick"], "$pick.output.owner == 'start'"),
    node("report", ["pick"], "$start.output.summary != ''"),
    node("quiet", ["pick"], "$start.output.summary == ''"),
    node("passed", ["pick"], "$start.output.verdict == 'pass'"),
  ];
  // Fixing start's own field changes nothing once start is hidden.
  const chosen = { "pick.owner": "refine", "start.verdict": "pass" };
  assert.deepEqual(ids(hiddenBy(nodes, chosen)), ["passed", "report", "start"]);
});

test("hiddenBy never judges a condition joined with ||", () => {
  const nodes = [
    node("pick"),
    node("either", ["pick"], "$pick.output.owner == 'start' || $pick.output.owner == 'skip'"),
  ];
  assert.deepEqual(ids(hiddenBy(nodes, { "pick.owner": "refine" })), []);
});

test("hiddenBy lets a test of a field nobody chose hold, and ignores dependencies on unknown nodes", () => {
  const nodes = [
    ...SCENARIO,
    node("ready", ["pick"], "$pick.output.ready == 'yes'"),
    node("orphan", ["gone"]),
    node("half", ["start", "gone"]),
  ];
  const hidden = hiddenBy(nodes, { "pick.owner": "refine" });
  assert.equal(hidden.has("ready"), false);
  assert.equal(hidden.has("orphan"), false);
  assert.equal(hidden.has("half"), true);
});

test("readersOf lists who reads each node's output, once per field, including a loop's own nodes", () => {
  const out = (source, field, where = "bash") => ({ kind: "output", source, field, where });
  const nodes = [
    node("a"),
    node("b", ["a"], "", {
      reads: [
        out("a", "x", "when"),
        out("a", "x"),
        out("a", ""),
        { kind: "input", source: "issue", field: "", where: "bash" },
        { kind: "artifact", source: "plan.md", field: "", where: "bash" },
      ],
    }),
    node("loop", ["b"], "", { children: [node("c", [], "", { reads: [out("a", "x"), out("b", "verdict")] })] }),
  ];
  assert.deepEqual(Object.fromEntries(readersOf(nodes)), {
    a: [
      { node: "b", field: "x" },
      { node: "b", field: "" },
      { node: "c", field: "x" },
    ],
    b: [{ node: "c", field: "verdict" }],
  });
});

test("filesOf lists the nodes that name each artifact file, once each", () => {
  const file = (source) => ({ kind: "artifact", source, field: "", where: "bash" });
  const nodes = [
    node("plan", [], "", { reads: [file("plan.md"), file("plan.md")] }),
    node("build", ["plan"], "", {
      reads: [file("plan.md"), { kind: "output", source: "plan", field: "", where: "bash" }],
    }),
    node("loop", ["build"], "", { children: [node("round", [], "", { reads: [file("{plan.issue}/notes.md")] })] }),
  ];
  assert.deepEqual(Object.fromEntries(filesOf(nodes)), {
    "plan.md": ["plan", "build"],
    "{plan.issue}/notes.md": ["round"],
  });
});

test("issuesByNode files each issue under the node it names, and the rest under the workflow", () => {
  const nodes = [node("pick"), node("loop", ["pick"], "", { children: [node("round")] })];
  const issue = (at, message) => ({ node: at, message });
  const { byNode, general } = issuesByNode(nodes, [
    issue("pick", "one"),
    issue("round", "two"),
    issue("pick", "three"),
    issue("helper.step", "an included node's id"),
    issue("", "the whole workflow"),
  ]);
  assert.deepEqual(Object.fromEntries(byNode), {
    pick: [issue("pick", "one"), issue("pick", "three")],
    round: [issue("round", "two")],
  });
  assert.deepEqual(general, [issue("helper.step", "an included node's id"), issue("", "the whole workflow")]);
  assert.deepEqual(issuesByNode(nodes, undefined), { byNode: new Map(), general: [] });
});

test("firstSentence takes the first sentence of the first paragraph on one line", () => {
  assert.equal(firstSentence("Picks the next\n  issue. Then builds it."), "Picks the next issue.");
  assert.equal(firstSentence("Wait! Really?"), "Wait!");
  assert.equal(firstSentence("Is it ready?"), "Is it ready?");
  // A dot inside a word or number ends nothing.
  assert.equal(firstSentence("Uses v1.5 of node.js now. Later"), "Uses v1.5 of node.js now.");
  assert.equal(firstSentence("No full stop here\n\nSecond paragraph."), "No full stop here");
  assert.equal(firstSentence(""), "");
  assert.equal(firstSentence(undefined), "");
});

test("firstSentence cuts a sentence over the limit to the limit, ending in ...", () => {
  const kept = "a".repeat(180);
  assert.equal(firstSentence(kept), kept);
  const cut = firstSentence("a".repeat(181));
  assert.equal(cut, `${"a".repeat(177)}...`);
  assert.equal(cut.length, 180);
  assert.equal(firstSentence("Seventeen letters. More", 10), "Sevente...");
});

test("KIND_LABELS names every kind of node the map gives", () => {
  const kinds = ["bash", "script", "command", "prompt", "include", "loop_group", "loop", "approval", "wait", "cancel"];
  assert.deepEqual(Object.keys(KIND_LABELS).sort(), [...kinds].sort());
  assert.ok(Object.values(KIND_LABELS).every((label) => typeof label === "string" && label));
});

test("whatLine names a script by its comment, or by its file and command as code", () => {
  const script = (what) => whatLine({ what: { kind: "script", ...what } });
  assert.deepEqual(script({ doc: "Reads the ledger. Then more.", file: "ledger.sh" }), {
    text: "Reads the ledger.",
    code: false,
  });
  assert.deepEqual(script({ file: "scripts/pick.sh", command: "next" }), { text: "scripts/pick.sh next", code: true });
  assert.deepEqual(script({ file: "scripts/pick.sh" }), { text: "scripts/pick.sh", code: true });
});

test("whatLine names a command by its title, then its summary, then its name", () => {
  const command = (what) => whatLine({ what: { kind: "command", ...what } });
  assert.deepEqual(command({ title: "Assess", summary: "Weighs it. More.", name: "assess" }), {
    text: "Assess",
    code: false,
  });
  assert.deepEqual(command({ summary: "Weighs it. More.", name: "assess" }), { text: "Weighs it.", code: false });
  assert.deepEqual(command({ name: "assess", missing: true }), { text: "assess", code: false });
  assert.deepEqual(command({}), { text: "", code: false });
});

test("whatLine says what an include, shell, inline script and prompt do", () => {
  const line = (what) => whatLine({ what });
  assert.deepEqual(line({ kind: "include", workflow: "helper" }), { text: "Runs the helper workflow", code: false });
  assert.deepEqual(line({ kind: "shell", summary: "gh issue list" }), { text: "gh issue list", code: true });
  assert.deepEqual(line({ kind: "shell" }), { text: "", code: true });
  assert.deepEqual(line({ kind: "inline", runtime: "bun", summary: "console.log(1)" }), {
    text: "console.log(1)",
    code: true,
  });
  assert.deepEqual(line({ kind: "prompt", summary: "Pick the next issue." }), {
    text: "Pick the next issue.",
    code: false,
  });
  assert.deepEqual(line({ kind: "prompt" }), { text: "", code: false });
});

test("whatLine says nothing for a loop or any other kind, nor for a node without what", () => {
  assert.deepEqual(whatLine({ what: { kind: "loop_group", summary: "{nodes: [...]}" } }), { text: "", code: false });
  assert.deepEqual(whatLine({ what: { kind: "approval", summary: "{message: ok}" } }), { text: "", code: false });
  assert.deepEqual(whatLine({}), { text: "", code: false });
});

test("workflowHref escapes the name into one hash path segment", () => {
  assert.equal(workflowHref("build"), "#/workflows/build");
  assert.equal(workflowHref("a b/c?d#e%"), "#/workflows/a%20b%2Fc%3Fd%23e%25");
});

test("joined puts a comma between items for el() to append", () => {
  assert.deepEqual(joined([]), []);
  assert.deepEqual(joined(["a"]), [["", "a"]]);
  assert.deepEqual(joined(["a", "b", "c"]), [
    ["", "a"],
    [", ", "b"],
    [", ", "c"],
  ]);
});

test("paragraphs splits on blank lines and puts each paragraph on one line", () => {
  assert.deepEqual(paragraphs("One\n  line.\n\n\n  Two  \n \n   \n"), ["One line.", "Two"]);
  assert.deepEqual(paragraphs(undefined), []);
  assert.deepEqual(paragraphs("   "), []);
});
