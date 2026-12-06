// The Workflows page's side panel for the node the reader picked: why it is
// there, what it does, when it runs, what it reads and gives, the settings it
// runs with, and the lines of YAML it comes from.
import { plural } from "../format.js";
import { el } from "./dom.js";
import { everyNode, filesOf, readableCondition } from "./workflow-model.js";
import { firstSentence, joined, KIND_LABELS, paragraphs, workflowHref } from "./workflow-text.js";

const link = (name) => el("a", { href: workflowHref(name) }, name);
const TONES = { error: "error", warning: "warn" };

function part(title, ...children) {
  const body = children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false && c !== "");
  return body.length ? el("section", { class: "wf-part" }, el("h3", {}, title), body) : null;
}

function prose(text, empty) {
  const found = paragraphs(text);
  return found.length ? found.map((p) => el("p", {}, p)) : empty ? el("p", { class: "muted" }, empty) : null;
}

function more(label, text, open = false) {
  return text ? el("details", { class: "wf-more", open }, el("summary", {}, label), el("pre", {}, text)) : null;
}

function scriptPart(node, what) {
  // A script started with no command runs what its top-level code calls.
  const runner = what.command ? el("code", {}, what.command) : "The script";
  const where = what.function
    ? [runner, " runs ", el("code", {}, what.function), ` in ${what.file}`]
    : [runner, ` in ${what.file}`];
  const empty = what.code
    ? "The function it runs has no comment above it, so its code is all there is."
    : "BeeHAIve could not follow this call to a function in the script.";
  const other = (call) =>
    el(
      "li",
      {},
      el("code", {}, [call.file, call.command].filter(Boolean).join(" ")),
      call.function ? [", which runs ", el("code", {}, call.function)] : "",
      call.doc ? el("div", { class: "muted" }, firstSentence(call.doc)) : null,
    );
  const others = what.others ?? [];
  return [
    prose(what.doc, empty),
    el("p", { class: "muted" }, where, what.line ? `, line ${what.line}` : ""),
    others.length ? [el("p", {}, "The node also runs:"), el("ul", { class: "wf-refs" }, others.map(other))] : null,
    what.header ? more("About the whole script", what.header) : null,
    more("The command's own code in the script's table", what.handler),
    more(what.handler ? `The code of ${what.function}` : "Its code", what.code),
    more("The node's shell", node.body),
  ];
}

function commandPart(what) {
  if (what.missing) return el("p", { class: "notice warn" }, `No command file named ${what.name} was found.`);
  return [
    what.title ? el("p", {}, el("strong", {}, what.title)) : null,
    prose(what.summary),
    el("p", { class: "muted" }, `The agent follows ${what.file ?? what.name}.`),
    more("The command's full text", what.text),
  ];
}

function loopPart(node) {
  const loop = node.loop;
  return [
    el("p", {}, `Runs its own ${plural(node.children.length, "node")} up to ${loop.max ?? "?"} times.`),
    loop.untilDoc ? el("p", { class: "wf-note" }, loop.untilDoc) : null,
    loop.onExhausted ? el("p", { class: "muted" }, `After the last round it counts as ${loop.onExhausted}.`) : null,
    loop.freshContext ? el("p", { class: "muted" }, "Each round's agents start with a fresh context.") : null,
    more("The stop check", loop.until),
  ];
}

function whatPart(node) {
  const what = node.what ?? {};
  switch (what.kind) {
    case "script":
      return scriptPart(node, what);
    case "command":
      return commandPart(what);
    case "prompt":
      return [el("p", {}, "An agent session follows this prompt."), more("The prompt", node.body, true)];
    case "inline":
      return [
        el("p", {}, `A ${what.runtime || "script"} script written into the node.`),
        more("Its code", node.body, true),
      ];
    case "shell":
      return [el("p", {}, "Shell written into the node."), more("Its shell", node.body, true)];
  }
  if (node.loop) return loopPart(node);
  if (node.include) return el("p", {}, "Runs ", link(node.include.workflow), " as part of this run.");
  return what.summary ? el("p", {}, el("code", {}, what.summary)) : null;
}

// Node ids as buttons that pick those nodes, when this map has them.
function buttons(ids, pickId) {
  return joined(ids.map((id) => el("button", { type: "button", class: "linklike", onclick: () => pickId(id) }, id)));
}

function whenPart(node, pickId) {
  const deps = node.dependsOn ?? [];
  return [
    deps.length ? el("p", {}, "After ", buttons(deps, pickId), ".") : el("p", {}, "First: it waits on no other node."),
    node.triggerRule ? el("p", { class: "muted" }, `Trigger rule: ${node.triggerRule}.`) : null,
    node.when
      ? [el("p", {}, "Only if ", readableCondition(node.when), "."), el("pre", { class: "wf-code" }, node.when)]
      : null,
  ];
}

function readsPart(node, files, pickId) {
  const reads = node.reads ?? [];
  const outputs = reads.filter((r) => r.kind === "output");
  const inputs = reads.filter((r) => r.kind === "input");
  const touched = [...new Set(reads.filter((r) => r.kind === "artifact").map((r) => r.source))];
  const output = (r) =>
    el(
      "li",
      {},
      buttons([r.source], pickId),
      r.field ? `.${r.field}` : "'s whole output",
      el("span", { class: "muted" }, ` in ${r.where}`),
    );
  const file = (name) => {
    const others = (files.get(name) ?? []).filter((id) => id !== node.id);
    const shared = others.length ? [", which ", buttons(others, pickId), " also use"] : "";
    return el("p", {}, "The file ", el("code", {}, name), shared, ".");
  };
  return [
    outputs.length ? el("ul", { class: "wf-refs" }, outputs.map(output)) : null,
    inputs.length ? el("p", {}, "Workflow inputs: ", joined(inputs.map((r) => el("code", {}, r.source)))) : null,
    touched.map(file),
  ];
}

function producesPart(node, readers, pickId) {
  const mine = readers.get(node.id) ?? [];
  const wholes = mine.filter((r) => !r.field).map((r) => r.node);
  const field = (made) => {
    const users = mine.filter((r) => r.field === made.field).map((r) => r.node);
    return el(
      "div",
      { class: "wf-field" },
      el("code", {}, made.field),
      made.enum?.length ? ` is one of ${made.enum.join(", ")}` : made.type ? ` (${made.type})` : "",
      made.required ? "" : el("span", { class: "muted" }, ", optional"),
      el("div", { class: "muted" }, users.length ? ["Read by ", buttons(users, pickId)] : "Nothing here reads it."),
    );
  };
  return [
    (node.produces ?? []).map(field),
    wholes.length ? el("p", {}, "Its whole output goes to ", buttons(wholes, pickId), ".") : null,
  ];
}

function problemsPart(issues, checks) {
  return [...issues, ...checks].map((item) =>
    el(
      "div",
      { class: `notice ${TONES[item.level] ?? "muted"}` },
      item.code ? el("strong", {}, `${item.code}: `) : "",
      item.message,
      item.hint ? el("div", { class: "muted" }, item.hint) : null,
    ),
  );
}

function whyPart(node) {
  const note = (n) => el("p", { class: "wf-note" }, n.key ? [el("code", {}, n.key), " "] : null, n.text);
  return [prose(node.why, "No comment above this node says why it is there."), (node.notes ?? []).map(note)];
}

function settingsPart(node) {
  const row = ([key, value]) => [el("dt", {}, key), el("dd", {}, el("code", {}, value))];
  return node.settings?.length ? el("dl", { class: "wf-settings" }, node.settings.map(row)) : null;
}

// node: the picked node; scope: its map ({map, readers}); issues: Archon's
// for this node; pickId(id) picks another node of the same map; edit, while
// the editor is open, selects the node's lines in it.
export function inspector(node, scope, issues, pickId, edit = null) {
  const map = scope.map;
  const checks = (map.checks ?? []).filter((c) => c.node === node.id && c.level !== "info");
  const files = filesOf(map.nodes);
  const known = new Set(everyNode(map.nodes).map((n) => n.id));
  const pick = (id) => known.has(id) && pickId(id);
  const starts = (name) => el("p", {}, link(name), " as a run of its own, found in the script it calls.");
  return el(
    "div",
    { class: "wf-inspector-body" },
    el("h2", {}, node.id, " ", el("span", { class: "wf-kind" }, KIND_LABELS[node.kind] ?? node.kind)),
    map.file && node.lines ? el("p", { class: "muted" }, `${map.file}, line ${node.lines[1]}`) : null,
    edit ? el("button", { type: "button", onclick: edit }, "Select its lines in the editor") : null,
    part("Why", whyPart(node)),
    part("What it does", whatPart(node)),
    part("When it runs", whenPart(node, pick)),
    part("What it reads", readsPart(node, files, pick)),
    part("What it gives", producesPart(node, scope.readers, pick)),
    part("Starts", (node.starts ?? []).map(starts)),
    part("Runs with", settingsPart(node)),
    part("Problems", problemsPart(issues, checks)),
    part("Its YAML", more("Lines in the file", node.source)),
  );
}
