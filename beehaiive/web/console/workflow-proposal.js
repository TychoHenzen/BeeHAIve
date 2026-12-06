// The editor's Ask Claude panel. You say what to change, and Claude edits a
// copy of your text in a copy of the workflow's pack while Archon checks the
// result. You then read Claude's explanation, Archon's verdict and the lines
// Claude changed, and you either use the proposal as your draft or throw it
// away. Nothing is saved until you save the draft.
import { formatCost, formatDuration, plural } from "../format.js";
import { el, notice, replace } from "./dom.js";
import { changesOf } from "./workflow-changes.js";

// How often the panel asks how a running proposal stands.
const POLL = 2000;
const sessionHref = (id) => `#/session/${encodeURIComponent(id)}`;
const CHANGED_SINCE =
  "You changed the text after you asked Claude. Using the proposal replaces those changes with Claude's text.";

function verdict(proposal) {
  const check = proposal.check;
  if (!check) return el("p", { class: "muted" }, "Claude left the file as it was.");
  if (check.error) return notice(`Archon could not check the proposal: ${check.error}`, "warn");
  const issues = check.issues ?? [];
  const errors = issues.filter((i) => i.level === "error").length;
  const said = check.valid
    ? issues.length
      ? `Archon loads the proposal, with ${plural(issues.length, "warning")}.`
      : "Archon loads the proposal with no issues."
    : `Archon would not load the proposal: ${plural(errors, "error")}.`;
  const item = (i) => el("li", {}, i.node ? [el("code", {}, i.node), ": "] : "", i.message);
  return el(
    "div",
    { class: `notice ${check.valid ? "muted" : "warn"}` },
    said,
    issues.length ? el("ul", {}, issues.map(item)) : null,
  );
}

// options: api; name, the workflow; current(), the editor's text now;
// use(text), which makes text the editor's draft.
export function proposalPanel({ api, name, current, use }) {
  let alive = true;
  let timer = 0;
  const instruction = el("textarea", {
    class: "wf-ask",
    rows: "3",
    "aria-label": "What Claude should change",
    placeholder: "For example: after the review node, add one that posts a summary comment.",
  });
  const ask = el("button", { type: "button" }, "Ask Claude");
  const body = el("div", { class: "wf-proposal-body", "aria-live": "polite" });
  const element = el(
    "details",
    { class: "wf-proposal" },
    el("summary", {}, "Ask Claude to change it"),
    el(
      "p",
      { class: "muted" },
      "Claude edits a copy of the text above, with the pack's commands and scripts beside it, and Archon checks " +
        "the result. You see what Claude changed before anything reaches the editor, and nothing is saved until " +
        "you save the draft.",
    ),
    instruction,
    el("div", { class: "row" }, ask),
    body,
  );

  function clear() {
    replace(body);
    ask.disabled = false;
  }

  function forget() {
    api.dropProposal(name).catch(() => {});
    clear();
  }

  function finished(proposal) {
    const { count, view } = changesOf(proposal.sent, proposal.proposed ?? "", "Claude changed no line.");
    const changed = count.added || count.gone;
    const others = proposal.others ?? [];
    const take = () => {
      if (current() !== proposal.sent && !window.confirm(CHANGED_SINCE)) return;
      use(proposal.proposed);
      forget();
    };
    return [
      el("h3", {}, `Claude's proposal: ${plural(count.added, "line")} added, ${count.gone} removed`),
      el("p", { class: "wf-note" }, `You asked: ${proposal.instruction}`),
      // Claude often answers with a list, so its line breaks are kept.
      proposal.explanation ? el("div", { class: "wf-explanation" }, proposal.explanation.trim()) : null,
      el(
        "p",
        { class: "muted" },
        `Claude took ${formatDuration(proposal.seconds)}`,
        proposal.cost === null ? "" : ` and cost ${formatCost(proposal.cost)}`,
        ". ",
        proposal.session ? el("a", { href: sessionHref(proposal.session) }, "See what it did") : "",
      ),
      others.length
        ? notice(`Claude also changed ${others.join(", ")}. Only the workflow file is kept, not those.`, "warn")
        : null,
      verdict(proposal),
      view,
      el(
        "div",
        { class: "row" },
        changed ? el("button", { type: "button", class: "primary", onclick: take }, "Use this as my draft") : null,
        el("button", { type: "button", onclick: forget }, changed ? "Throw it away" : "Close"),
      ),
    ];
  }

  function show(proposal) {
    clearTimeout(timer);
    ask.disabled = proposal.state === "running";
    if (proposal.state === "running") {
      const stop = () => api.dropProposal(name).then((p) => alive && show(p), failed);
      const cancel = el("button", { type: "button", onclick: stop }, "Stop Claude");
      const said = `Claude is working on "${proposal.instruction}": ${formatDuration(proposal.seconds)} so far.`;
      replace(body, el("p", {}, said), cancel);
      timer = setTimeout(refresh, POLL);
    } else if (proposal.state === "done") {
      replace(body, finished(proposal));
    } else {
      const said = proposal.state === "cancelled" ? "You stopped Claude, so there is no proposal." : proposal.error;
      const tone = proposal.state === "cancelled" ? "muted" : "error";
      replace(body, notice(said, tone), el("button", { type: "button", onclick: forget }, "Close"));
    }
    element.open = true;
  }

  function failed(error) {
    if (!alive) return;
    ask.disabled = false;
    replace(body, notice(`BeeHAIve could not reach Claude's proposal: ${error.message}`, "error"));
  }

  // Asks again while Claude works. One failed answer does not end the
  // watch, because Claude carries on in the server either way.
  function refresh() {
    api
      .workflowProposal(name)
      .then((proposal) => alive && show(proposal))
      .catch((error) => {
        if (!alive) return;
        if (error.status === 404) return clear();
        replace(body, notice(`BeeHAIve lost track of Claude for a moment, so it asks again: ${error.message}`, "warn"));
        timer = setTimeout(refresh, POLL * 3);
      });
  }

  ask.addEventListener("click", () => {
    const wanted = instruction.value.trim();
    if (!wanted) {
      replace(body, notice("Say what Claude should change first.", "warn"));
      return;
    }
    ask.disabled = true;
    api
      .proposeWorkflow(name, wanted, current())
      .then((proposal) => alive && show(proposal))
      .catch(failed);
  });

  // A proposal started before you left the page is picked up again.
  api
    .workflowProposal(name)
    .then((proposal) => alive && show(proposal))
    .catch(() => {});

  return {
    element,
    dispose() {
      alive = false;
      clearTimeout(timer);
    },
  };
}
