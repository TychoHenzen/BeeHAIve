// The Workflows page's list: every workflow file in Archon's home, grouped by
// the pack it ships in, with which workflows each one runs and is run by,
// then the workflows Archon bundles.
import { el, notice } from "./dom.js";
import { joined, workflowHref } from "./workflow-text.js";

function names(label, list) {
  const links = joined(list.map((name) => el("a", { href: workflowHref(name) }, name)));
  return list.length ? el("span", { class: "wf-names" }, label, links) : null;
}

function row(workflow) {
  return el(
    "li",
    { class: "wf-row", "data-name": workflow.name.toLowerCase() },
    el(
      "div",
      { class: "wf-row-head" },
      el("a", { href: workflowHref(workflow.name) }, el("strong", {}, workflow.name)),
      workflow.entrypoint ? el("span", { class: "wf-badge" }, "Entry point") : null,
    ),
    workflow.description ? el("p", { class: "muted" }, workflow.description) : null,
    el(
      "div",
      { class: "wf-row-links" },
      names("Runs ", workflow.includes ?? []),
      names("Run by ", workflow.includedBy ?? []),
    ),
    workflow.error ? el("p", { class: "notice error" }, `It does not parse: ${workflow.error}`) : null,
  );
}

// library: GET /api/archon/workflows.
export function workflowList(library) {
  const packs = Map.groupBy(library.workflows ?? [], (w) => w.pack || "");
  const groups = [...packs].sort(([a], [b]) => (a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)));
  const filter = el("input", { type: "search", placeholder: "Find a workflow", "aria-label": "Find a workflow" });
  const sections = [
    ...groups.map(([pack, rows]) =>
      el(
        "section",
        { class: "panel wf-pack" },
        el("h2", {}, pack ? `The ${pack} pack` : "Not in a pack"),
        el("ul", { class: "wf-rows" }, rows.map(row)),
      ),
    ),
    el(
      "section",
      { class: "panel wf-pack" },
      el("h2", {}, "Bundled with Archon"),
      library.archonAnswered
        ? el(
            "ul",
            { class: "wf-rows" },
            (library.bundled ?? []).map((w) => row({ ...w, includes: [], includedBy: [] })),
          )
        : notice("Archon is not answering, so the workflows it bundles are not listed."),
    ),
  ];
  filter.addEventListener("input", () => {
    const wanted = filter.value.trim().toLowerCase();
    for (const item of sections.flatMap((s) => [...s.querySelectorAll(".wf-row")])) {
      item.hidden = Boolean(wanted) && !item.dataset.name.includes(wanted);
    }
  });
  return [
    el(
      "div",
      { class: "page-head" },
      el("h1", {}, "Workflows"),
      el(
        "p",
        { class: "muted" },
        "Every workflow Archon can run: why each node is there, what it does, and where its data goes. " +
          "Pick one to see its map.",
      ),
    ),
    el("div", { class: "row" }, filter),
    sections,
  ];
}
