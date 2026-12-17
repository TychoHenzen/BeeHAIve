// What each run did, as BeeHAIve reads it from the run's terminal record
// (/api/archon/runs/outcomes). No DOM here, so node --test covers every rule
// (tests/console-run-outcomes.test.mjs).
import { runTone } from "./model.js";

const FINISHED = {
  worked: { tone: "worked", label: "did work" },
  scripted: { tone: "scripted", label: "script only" },
  idle: { tone: "idle", label: "nothing to do" },
  failed: { tone: "failed", label: "failed" },
  cancelled: { tone: "cancelled", label: "cancelled" },
  unclear: { tone: "completed", label: "completed" },
};

// The word a run is shown with. A live run, or one whose outcome is not read
// yet, keeps Archon's status; a finished one says what it did.
export function outcomeBadge(run, outcome) {
  const finished = FINISHED[outcome?.kind];
  if (!finished) {
    const tone = runTone(run);
    return { tone, label: tone };
  }
  // A run that did something and then stopped to wait for you says so, with
  // or without a model call.
  if (outcome.held && (outcome.kind === "worked" || outcome.kind === "scripted")) {
    return { tone: "held", label: `${finished.label}, held` };
  }
  return finished;
}

// The line under a run's title: what it did, or why it failed.
export function outcomeLine(outcome) {
  if (!outcome?.headline) return null;
  if (outcome.kind === "failed" || outcome.kind === "cancelled") {
    const where = outcome.causeNode ? ` (in ${outcome.causeNode})` : "";
    return { tone: outcome.transient ? "transient" : "failed", text: `${outcome.headline}${where}` };
  }
  return { tone: outcome.kind, text: outcome.headline };
}

// The outcome BeeHAIve read for a run, while it still describes the run. An
// outcome holds the status the run had when it was read, and Archon can
// change a failed run later: abandoning it cancels it, and resuming it runs
// it again. An outcome read under another status is stale, so it is null.
export function outcomeOf(run, outcomes) {
  const outcome = outcomes?.[run?.id];
  return outcome && outcome.status === run.status ? outcome : null;
}

// Consecutive idle checks fold into one entry, so the runs that did something
// stand out. Folding never reorders: the list stays newest first.
export function foldIdle(runs, outcomes, fold = true) {
  const entries = [];
  let group = null;
  for (const run of runs ?? []) {
    const outcome = outcomeOf(run, outcomes);
    if (fold && outcome?.kind === "idle") {
      if (!group) {
        group = { type: "idle", runs: [] };
        entries.push(group);
      }
      group.runs.push(run);
      continue;
    }
    group = null;
    entries.push({ type: "run", run, outcome });
  }
  return entries;
}

// "5 idle checks" and which workflows they were, most first.
export function idleSummary(runs) {
  const counts = new Map();
  for (const run of runs ?? []) {
    const name = run.workflow_name ?? "unknown";
    counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  const total = runs?.length ?? 0;
  const parts = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([name, n]) => `${name} ${n}`);
  return { title: `${total} idle check${total === 1 ? "" : "s"}`, detail: parts.join(", ") };
}

// The runs whose outcome is worth asking for: not read yet, read under a
// status the run no longer has, or still going.
export function outcomesToRead(runs, known) {
  return (runs ?? []).filter((run) => {
    const outcome = outcomeOf(run, known);
    return !outcome || outcome.kind === "active";
  }).map((run) => run.id);
}

// The outcomes endpoint takes at most this many ids per request
// (beehaiive/routes/archon_tools/outcomes.py).
export const OUTCOME_BATCH = 200;

// A list cut into batches of at most `size`.
export function batches(list, size = OUTCOME_BATCH) {
  const out = [];
  for (let at = 0; at < list.length; at += size) out.push(list.slice(at, at + size));
  return out;
}

const REPOSITORY = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;

// The GitHub page of a project Archon names owner/name, so "#12" can link.
export function repositoryUrl(name) {
  return REPOSITORY.test(name ?? "") ? `https://github.com/${name}` : null;
}

// The issue a run names, when its headline does not already say "#N".
export function extraIssue(outcome) {
  const issue = outcome?.issue;
  if (!Number.isInteger(issue) || issue <= 0) return null;
  return new RegExp(`#${issue}\\b`).test(outcome.headline ?? "") ? null : issue;
}
