// Pure decisions the console pages make about Archon data. No DOM here, so
// node --test covers every rule (tests/console-model.test.mjs).

// Archon writes some times as "2026-11-22 14:54:47" (UTC, no zone) and others
// as ISO. Date.parse would read the first as local time.
export function toIso(value) {
  if (typeof value !== "string" || !value) return null;
  if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d+)?$/.test(value)) {
    return `${value.replace(" ", "T")}Z`;
  }
  return value;
}

export function secondsBetween(startIso, endIso, nowMs) {
  const start = Date.parse(toIso(startIso) ?? "");
  if (Number.isNaN(start)) return null;
  const end = endIso ? Date.parse(toIso(endIso) ?? "") : nowMs;
  if (Number.isNaN(end)) return null;
  return Math.max(0, (end - start) / 1000);
}

export const STATUS_FILTERS = ["running", "paused", "failed", "completed", "all"];

const LIVE = new Set(["pending", "running", "paused"]);

// The one word a run is shown with. A run can finish ("completed") with a
// failed outcome; that reads as failed.
export function runTone(run) {
  const status = run?.status ?? "unknown";
  if (status === "completed" && run?.outcome && run.outcome !== "succeeded") {
    return run.outcome === "failed" ? "failed" : run.outcome;
  }
  return status;
}

export function isLive(run) {
  return LIVE.has(run?.status);
}

// Which controls a run offers. Mirrors the CLI: cancel and abandon stop a live
// run; resume restarts a failed one from its completed nodes.
export function runActions(run) {
  const status = run?.status;
  if (status === "running" || status === "pending" || status === "paused") {
    return ["cancel", "abandon"];
  }
  if (status === "failed") return ["resume"];
  return [];
}

const PERSON_KINDS = new Set(["awaiting_response", "attention", "stalled_tool_calls", "unreadable"]);

export function needsPerson(attention) {
  return PERSON_KINDS.has(attention?.kind);
}

// Names one pause, so a refresh keeps a half-typed answer only while the run
// still waits at that pause. An approval gate carries no occurrence, so two
// gates in a row differ only by their node and pause. `approval` is the run's
// metadata.approval when the caller has it.
export function pauseKey(attention, approval = null) {
  if (!needsPerson(attention)) return null;
  return JSON.stringify([
    attention.kind,
    attention.occurrence ?? null,
    attention.node ?? approval?.nodeId ?? null,
    approval?.pauseId ?? attention.pausedAt ?? null,
    attention.calls?.length ?? null,
  ]);
}

export function attentionText(attention) {
  if (!attention) return "";
  switch (attention.kind) {
    case "awaiting_response":
    case "attention":
      return attention.message ?? "Waiting for an answer.";
    case "stalled_tool_calls": {
      const count = attention.calls?.length ?? 0;
      return `${count} tool call${count === 1 ? "" : "s"} stopped making progress.`;
    }
    case "usage_limit":
      return `Waiting for the usage limit to reset${attention.resumeAt ? ` at ${attention.resumeAt}` : ""}.`;
    case "blocked_on_child":
      return "Waiting on a child run.";
    case "blocked_on_children":
      return `Waiting on ${attention.childRunIds?.length ?? 0} child runs.`;
    case "unreadable":
      return `Archon could not read this pause (${attention.reason}).`;
    case "terminal":
      return `Ended ${attention.status}.`;
    default:
      return "";
  }
}

// The decisions an approval gate offers. A gate that declares none takes the
// classic approve and reject.
export function gateDecisions(approval) {
  const declared = Array.isArray(approval?.decisions) ? approval.decisions : [];
  const usable = declared.filter((d) => d && typeof d.id === "string");
  if (usable.length > 0) {
    return usable.map((d) => ({ id: d.id, label: d.label ?? d.id, does: d.does ?? d.description ?? "" }));
  }
  return [
    { id: "approve", label: "Approve", does: "" },
    { id: "reject", label: "Reject", does: "" },
  ];
}

export function expectedGate(approval) {
  if (!approval?.nodeId) return undefined;
  return approval.pauseId ? { nodeId: approval.nodeId, pauseId: approval.pauseId } : approval.nodeId;
}

// The body for POST .../answer from the person's picks in an attention form.
export function answerBody(attention, picked, text) {
  const body = { occurrence: attention.occurrence };
  if (attention.form === "select" || attention.form === "multi_select" || attention.form === "approval") {
    body.choose = picked;
  }
  if (text && text.trim()) body.text = text;
  return body;
}

export function answerReady(attention, picked, text) {
  if (attention.form === "message") return Boolean(text && text.trim());
  if (attention.form === "select" || attention.form === "approval") return picked.length === 1;
  if (attention.form === "multi_select") return picked.length > 0;
  return false;
}

// The pbi workflows write every question to the owner in one shape: an
// opening paragraph, more paragraphs, lettered choices one per line ("(a)
// ...", "(b) ..."), and a sentence that recommends one. The attention page
// shows the opening, folds the rest, and turns the choices into buttons.
// ASSUMPTION: that shape is the workflow's contract (archon-home
// resolve.md "Declare", ask.mjs REPLIES); a message off it gets no buttons.
const CHOICE = /^\(([a-z])\)\s+(\S.*)$/u;
const RECOMMENDS = /\brecommend\w*\b[^()\n]{0,40}\(([a-z])\)/iu;
export const HEADLINE_LIMIT = 280;

// The opening paragraph cut to a headline, at a sentence end when one falls
// in the second half of the limit, else at a word. `rest` is what was cut.
function headlineOf(paragraph) {
  if (paragraph.length <= HEADLINE_LIMIT) return { head: paragraph, rest: "" };
  const window = paragraph.slice(0, HEADLINE_LIMIT);
  const sentence = Math.max(window.lastIndexOf(". "), window.lastIndexOf("? "));
  if (sentence >= HEADLINE_LIMIT / 2) {
    return { head: paragraph.slice(0, sentence + 1), rest: paragraph.slice(sentence + 2) };
  }
  const word = window.lastIndexOf(" ") > 0 ? window.lastIndexOf(" ") : HEADLINE_LIMIT;
  return { head: `${paragraph.slice(0, word)} ...`, rest: `... ${paragraph.slice(word + 1)}` };
}

// {headline, more, choices: [{key, says, line}], recommended, why}. Choices
// count only when they run a, b, c... in order, at least two of them; with
// `lettered: false` (a form that declares its own options) none are read.
export function questionParts(message, { lettered = true } = {}) {
  const text = String(message ?? "").replace(/\r\n?/gu, "\n").trim();
  const lines = text.split("\n");
  const found = lines.map((line) => (lettered ? CHOICE.exec(line.trim()) : null));
  const choices = found.filter(Boolean).map(([line, key, says]) => ({ key, says: says.trim(), line: line.trim() }));
  const inOrder = choices.length >= 2 && choices.every((choice, at) => choice.key === String.fromCharCode(97 + at));
  const kept = inOrder ? lines.filter((_, at) => !found[at]) : lines;
  const paragraphs = kept.join("\n").split(/\n\s*\n/u).map((part) => part.trim()).filter(Boolean);
  const keys = new Set(inOrder ? choices.map((choice) => choice.key) : []);
  const recommending = paragraphs.findLastIndex((part) => keys.has(RECOMMENDS.exec(part)?.[1]?.toLowerCase()));
  const body = paragraphs.filter((_, at) => at !== recommending || paragraphs.length === 1);
  const { head, rest } = headlineOf(body[0] ?? "");
  return {
    headline: head,
    more: [rest, ...body.slice(1)].filter(Boolean).join("\n\n"),
    choices: inOrder ? choices : [],
    recommended: recommending >= 0 ? RECOMMENDS.exec(paragraphs[recommending])[1].toLowerCase() : null,
    why: recommending >= 0 && paragraphs.length > 1 ? paragraphs[recommending] : "",
  };
}

// A choice that asks the owner to write something ("Reply with how ...") is
// not a one-tap answer: the page sends them to the text box instead.
const WRITES = /\b(?:reply|answer|say|tell|write|explain)\b[^."]*\b(?:how|what|which|why|with)\b/iu;
export function writesAnswer(choice) {
  return WRITES.test(choice.says);
}

// Questions that offer the same choices, up to issue and other numbers, are
// one question asked several times, and the page answers them together. A
// question with no choices, or not in the message form, is never grouped.
export function questionGroupKey(item) {
  if (item?.kind !== "attention" || item.form !== "message") return null;
  const { choices } = questionParts(item.message);
  if (choices.length === 0) return null;
  const said = choices.map((choice) => choice.line.toLowerCase().replace(/#?\d+/gu, "#").replace(/\s+/gu, " "));
  return JSON.stringify([item.project?.key ?? "", item.workflow ?? "", said]);
}

// The queue as groups of items that ask the same question, biggest first;
// items that share nothing stay one to a group, in queue order.
export function questionGroups(items) {
  const groups = [];
  const byKey = new Map();
  for (const item of items) {
    const key = questionGroupKey(item);
    const group = key === null ? undefined : byKey.get(key);
    if (group) group.items.push(item);
    else {
      const fresh = { key, items: [item] };
      groups.push(fresh);
      if (key !== null) byKey.set(key, fresh);
    }
  }
  // Array.prototype.sort is stable, so equal sizes keep queue order.
  return groups.sort((a, b) => b.items.length - a.items.length);
}

// Declared workflow inputs as a list, in declaration order.
export function workflowInputs(workflow) {
  const inputs = workflow?.inputs;
  if (!inputs || typeof inputs !== "object") return [];
  return Object.entries(inputs).map(([name, spec]) => ({
    name,
    required: spec?.required === true,
    default: typeof spec?.default === "string" ? spec.default : null,
    description: typeof spec?.description === "string" ? spec.description : "",
  }));
}

// Required inputs the person has not filled. Whitespace does not count.
export function missingRequiredInputs(declared, values) {
  return declared
    .filter((input) => input.required && (values[input.name] ?? "").trim().length === 0)
    .map((input) => input.name);
}

// Only inputs the person filled. An untouched optional field is left out, so the
// workflow's own default applies rather than an empty string.
export function collectSuppliedInputs(declared, values) {
  const supplied = {};
  for (const input of declared) {
    const value = values[input.name] ?? "";
    if (value.trim().length > 0) supplied[input.name] = value;
  }
  return supplied;
}

// One line for a run event in the timeline.
export function eventLine(event) {
  const type = String(event?.event_type ?? "event").replaceAll("_", " ");
  const step = event?.step_name ? ` - ${event.step_name}` : "";
  const data = event?.data ?? {};
  const note = data.error ?? data.message ?? data.reason ?? data.status ?? "";
  return `${type}${step}${note ? `: ${String(note).slice(0, 200)}` : ""}`;
}

// The Pipeline page reads archon-home's ledger (/api/archon/pipeline): each
// open issue is stuck, asking, working or queued, and each queue can run or
// cannot. Stuck issues with the same cause share one entry, so a queue that
// cannot run reads as one problem instead of thirty.

const COUNT_ORDER = ["stuck", "asking", "working", "queued", "done"];
const QUEUE_PROBLEMS = new Set(["missing", "blocked", "silent", "stalled"]);

export function pipelineCounts(counts) {
  const parts = COUNT_ORDER.filter((state) => (counts?.[state] ?? 0) > 0).map((state) => `${counts[state]} ${state}`);
  return parts.length ? parts.join(", ") : "No open issues.";
}

export function queueProblems(queues) {
  return (queues ?? []).filter((queue) => QUEUE_PROBLEMS.has(queue.state));
}

// Stuck rows grouped by their exact reason, the largest group first.
export function stuckGroups(issues) {
  const groups = new Map();
  for (const row of issues ?? []) {
    if (row.state !== "stuck") continue;
    const group = groups.get(row.detail) ?? { detail: row.detail, rows: [] };
    group.rows.push(row);
    groups.set(row.detail, group);
  }
  return [...groups.values()].sort((a, b) => b.rows.length - a.rows.length || a.rows[0].issue - b.rows[0].issue);
}

export function githubUrl(repository, kind, number) {
  return `https://github.com/${repository}/${kind === "pull" ? "pull" : "issues"}/${number}`;
}

// A long reason's opening, cut at a word, or null when it is short enough to
// show whole. Park reasons can hold a whole stack trace.
export function reasonHead(text, limit = 280) {
  const flat = String(text ?? "");
  if (flat.length <= limit) return null;
  const cut = flat.lastIndexOf(" ", limit);
  return `${flat.slice(0, cut > limit / 2 ? cut : limit)}...`;
}
