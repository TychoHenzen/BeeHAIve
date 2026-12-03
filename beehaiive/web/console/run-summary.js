// The top of a run's page and its "What it did" panel. Both read the run
// through BeeHAIve's classifier (GET /api/archon/runs/outcomes), so this page
// names a run the same way the runs list does. The raw result and the full
// error stay on the page, folded away.
import { formatCost } from "../format.js";
import { ago, el, linkedText, runDuration } from "./dom.js";
import { isLive } from "./model.js";
import { extraIssue, outcomeBadge, outcomeLine, repositoryUrl } from "./run-outcomes.js";

// A request longer than this folds away behind its first words.
const REQUEST_SHOWN = 240;
// A step summary longer than this starts folded to three lines.
const STEP_SHOWN = 280;

export function runIcon(tone) {
  return el("span", { class: `run-icon tone-${tone}`, "aria-hidden": "true" });
}

// A <details> that stays open across the page's refreshes: `open` is a Set the
// page keeps, and `key` names this one in it.
export function collapsible(open, key, summary, children, className = "collapsible") {
  const node = el("details", { class: className, open: open.has(key) }, el("summary", {}, summary), children);
  node.addEventListener("toggle", () => (node.open ? open.add(key) : open.delete(key)));
  return node;
}

function headMeta(run, projectName) {
  const took = runDuration(run);
  const cost = formatCost(run.metadata?.total_cost_usd);
  return [
    projectName ?? run.codebase_name ?? "",
    run.started_at ? ["started ", ago(run.started_at)] : "",
    took ? `${isLive(run) ? "running for" : "took"} ${took}` : "",
    cost ? `${cost} spent` : "",
  ]
    .filter((part) => part !== "")
    .map((part) => el("span", {}, part));
}

function request(text, open) {
  if (!text) return null;
  if (text.length <= REQUEST_SHOWN) return el("p", { class: "run-request" }, text);
  const first = `${text.slice(0, REQUEST_SHOWN).trimEnd()}...`;
  return collapsible(open, "request", first, el("p", { class: "run-request" }, text), "run-request");
}

export function runHead(run, outcome, { projectName, actions, open }) {
  const { tone, label } = outcomeBadge(run, outcome);
  return [
    el("a", { class: "back", href: "#/runs" }, "All runs"),
    el(
      "div",
      { class: "run-head" },
      runIcon(tone),
      el(
        "div",
        { class: "run-head-main" },
        el("div", { class: "run-head-title" }, el("h1", {}, run.workflow_name), el("span", { class: `pill tone-${tone}` }, label)),
        el("p", { class: "run-head-meta muted" }, headMeta(run, projectName)),
        request(run.user_message, open),
      ),
      actions.length ? el("div", { class: "run-actions" }, actions) : null,
    ),
  ];
}

// A step's summary or block reason is often a long report, so a long one
// shows three lines until the reader asks for all of it.
function foldedText(text, className, repo, open, key) {
  if (!text) return null;
  const summary = el("p", { class: className }, linkedText(text, repo));
  if (text.length <= STEP_SHOWN) return summary;
  const label = () => (open.has(key) ? "Show less" : "Show all");
  summary.classList.toggle("clamped", !open.has(key));
  const toggle = el("button", { type: "button", class: "linklike small" }, label());
  toggle.addEventListener("click", () => {
    if (open.has(key)) open.delete(key);
    else open.add(key);
    summary.classList.toggle("clamped", !open.has(key));
    toggle.textContent = label();
  });
  return [summary, toggle];
}

function stepCard(step, repo, open, index) {
  return el(
    "li",
    { class: "step-card" },
    el(
      "div",
      { class: "step-body" },
      el(
        "div",
        { class: "step-head" },
        el("strong", {}, step.owner || "Step"),
        step.outcome ? el("span", { class: "pill" }, step.outcome) : null,
        step.issue && repo ? linkedText(`#${step.issue}`, repo) : null,
      ),
      foldedText(step.summary, "step-summary", repo, open, `step-${index}`),
      foldedText(step.blocked && `Blocked: ${step.blocked}`, "step-blocked", repo, open, `blocked-${index}`),
    ),
  );
}

// What the run did, from its outcome; without one (a live run, or the
// classifier could not be read) only Archon's own error and result show.
export function outcomePanel(run, outcome, open) {
  const record = run.terminal_record;
  const line = outcomeLine(outcome);
  if (!record && !line) return null;
  const repo = repositoryUrl(run.codebase_name);
  const extra = extraIssue(outcome);
  const steps = outcome?.steps ?? [];
  const value = record?.returns?.value;
  return el(
    "section",
    { class: "panel" },
    el("h2", {}, "What it did"),
    line
      ? el(
          "p",
          { class: `outcome-headline tone-${line.tone}` },
          linkedText(line.text, repo),
          extra && repo ? [" ", linkedText(`#${extra}`, repo)] : null,
          line.tone === "transient" ? el("span", { class: "pill tone-transient" }, "network") : null,
        )
      : null,
    !line && record?.first_failed_node ? el("p", {}, "First failed node: ", el("code", {}, record.first_failed_node)) : null,
    steps.length ? el("ol", { class: "step-cards" }, steps.map((step, index) => stepCard(step, repo, open, index))) : null,
    record?.error && !line ? el("pre", { class: "json error" }, record.error) : null,
    record?.error && line ? collapsible(open, "error", "Full error", el("pre", { class: "json error" }, record.error)) : null,
    value !== undefined ? collapsible(open, "raw", "Raw result", el("pre", { class: "json" }, JSON.stringify(value, null, 2))) : null,
  );
}
