// The top of one workflow's page: what the workflow is for, where its file
// lives, what runs it, and its inputs.
import { plural } from "../format.js";
import { el, notice } from "./dom.js";
import { joined, paragraphs, workflowHref } from "./workflow-text.js";

const BUNDLED = "Archon bundles this workflow. It has no file in your Archon home, so it has no comments.";

// One line of where the workflow lives and what runs it.
function facts(map) {
  const runBy = (map.includedBy ?? []).map((name) => el("a", { href: workflowHref(name) }, name));
  const parts = [
    map.file ? [map.file, map.entrypoint ? ", an entry point of its pack" : ""] : null,
    runBy.length ? ["Run by ", joined(runBy)] : null,
    map.returns ? `Hands back what ${map.returns} gives` : null,
  ].filter(Boolean);
  return el("p", { class: "muted wf-facts" }, parts.map((part, i) => [i ? ". " : "", part]), parts.length ? "." : "");
}

// The rest of the description and the inputs, folded away.
function details(rest, inputs) {
  if (!rest.length && !inputs.length) return null;
  const input = (i) => [el("dt", {}, el("code", {}, i.name)), el("dd", {}, i.description)];
  const summary = inputs.length
    ? `The rest of its description, and its ${plural(inputs.length, "input")}`
    : "The rest of its description";
  return el(
    "details",
    {},
    el("summary", {}, summary),
    rest.map((p) => el("p", {}, p)),
    inputs.length ? el("dl", { class: "wf-settings" }, inputs.map(input)) : null,
  );
}

// map: GET /api/archon/workflows/<name>.
export function workflowHeader(map) {
  const about = paragraphs(map.description);
  return el(
    "div",
    { class: "page-head wf-head" },
    el("p", { class: "muted" }, el("a", { href: "#/workflows" }, "Workflows"), map.pack ? ` / ${map.pack}` : ""),
    el("h1", {}, map.name),
    about.length ? el("p", {}, about[0]) : null,
    map.file ? null : notice(BUNDLED),
    facts(map),
    details(about.slice(1), map.inputs ?? []),
  );
}
