// Archon 0.16's attention queue (GET /api/runs/attention) lists items of its
// own shape, not a run's attention record. An item is named by its `ref`, and
// the run it is about sits under `run`, `askedIn`, `waitingIn`, `stoppedIn` or
// `failedIn`
// depending on its kind, or nowhere for a start that made no run. These read
// that shape so the Attention page never reaches into it.
import { answerFields, questionParts } from "./model.js";

// The run an item is about, as { id, workflow }, or null when there is none.
export function itemRun(item) {
  const run = item?.run;
  if (run?.id) return { id: run.id, workflow: run.workflow ?? null };
  const held = item?.askedIn ?? item?.waitingIn ?? item?.stoppedIn ?? item?.failedIn;
  return held?.runId ? { id: held.runId, workflow: held.workflow ?? null } : null;
}

export function itemWorkflow(item) {
  return itemRun(item)?.workflow ?? item?.start?.workflow ?? null;
}

// Names one item as Archon last wrote it, so a refresh keeps a half-typed
// answer while the item stays the same and rebuilds it once Archon changes it
// or starts or stops refusing an answer to it. `refusal` is from itemRefusal.
export function itemKey(item, refusal = null) {
  return JSON.stringify([item?.ref ?? null, item?.revision ?? null, refusal]);
}

// The body for POST /api/attention/answer. A queue item is answered by its
// ref, the one handle every item has: an ask that a finished run left has no
// run to answer through.
export function itemAnswerBody(item, picked, text) {
  return { ref: item.ref, ...answerFields(item.form, picked, text) };
}

// Why Archon will not take an answer to this item from here, or null.
export function itemRefusal(queue, item) {
  const reason = queue?.answerRefusals?.[item?.ref];
  return typeof reason === "string" && reason ? reason : null;
}

const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

// A start that never became a run: what was being started, that nothing runs
// from it, and the command that clears it. The card used to read "A start of
// pbi-build-queue for an item was lost while it was being prepared", which
// named no project and no way out (owner, 2026-12-12). The card shows the
// paragraphs as they are, the command on a line of its own.
// ASSUMPTION: `archon trigger recover-preparation <receipt> <binding> --owner
// <owner-id> --yes` is how Archon 0.18 resets such a start (its own help).
function lostStartText(item) {
  const start = item.start ?? {};
  const what = start.workflow ?? "a run";
  const about = start.itemKey ? ` for ${start.itemKey}` : "";
  const where = item.project?.key ? ` in ${item.project.key}` : "";
  const trigger = start.bindingId ? ` (trigger ${start.bindingId})` : "";
  const headline =
    `Archon began starting ${what}${about}${where}${trigger}, and the process doing that ` +
    `went away before a run existed. Nothing is running from that start.`;
  if (!start.receiptId || !start.bindingId || !start.ownerId) return headline;
  return [
    headline,
    "Archon still counts the start as under way until someone resets it, and the trigger's later starts " +
      "may be refused meanwhile. To reset it, make sure no Archon process is still working on it, then run:",
    `archon trigger recover-preparation ${start.receiptId} ${start.bindingId} --owner ${start.ownerId} --yes`,
  ].join("\n\n");
}

// What an item says: a question's own message, or a sentence or two for an
// item that is not a question.
export function itemText(item) {
  switch (item?.kind) {
    case "attention":
    case "awaiting_response":
      return item.message ?? "Waiting for an answer.";
    case "usage_limit":
      return `Waiting for the usage limit to reset${item.resetAt ? ` at ${item.resetAt}` : ""}.`;
    case "unreadable":
      return `Archon could not read this pause (${item.reason}).`;
    case "owner_lost":
      return `The process that owned this run is gone; Archon last saw it ${item.observedStatus}.`;
    case "overdue_wait":
      return `Still waiting past ${item.deadline ?? "its deadline"} for ` +
        `${(item.waits ?? []).map((wait) => wait.about).join("; ") || "an event"}.`;
    case "stopped":
      return `Stopped${item.stoppedIn?.outcome ? ` (${item.stoppedIn.outcome})` : ""}: ` +
        `${item.summary ?? item.failed?.error ?? "no summary"}`;
    case "run_failed":
      return `${itemWorkflow(item) ?? "The run"} failed: ${item.failed?.error ?? "Archon recorded no error"}`;
    case "refused_start":
      return `Archon refused to start ${item.start?.workflow ?? "a run"} for ` +
        `${item.start?.itemKey ?? "an item"}: ${item.start?.reason ?? "no reason given"}`;
    case "preparation_lost":
      return lostStartText(item);
    case "unreadable_start":
      return `Archon could not read a start request for ${item.start?.resource} ` +
        `(${plural(item.start?.behind ?? 0, "request")} behind it).`;
    default:
      return "";
  }
}

// The failed runs on the queue whose cause BeeHAIve has not read yet, as run
// ids. `causes` maps an item's key (itemKey) to the outcome read for it. A
// cause is read once for each revision of an item, because every read costs
// Archon a run detail.
export function failedToRead(items, causes) {
  return (items ?? [])
    .filter((item) => item?.kind === "run_failed" && itemRun(item) && !causes.has(itemKey(item)))
    .map((item) => itemRun(item).id);
}

// What a failed run's card says. Archon's own line about a failed run is cut
// short and often starts partway through the output, so the card says the
// cause BeeHAIve read (`outcome`, from /api/archon/runs/outcomes): which node
// failed and why, with the longer message as `more` to fold under it. Until
// that cause is read, or when there is none, it says Archon's line.
export function failedParts(item, outcome) {
  if (outcome?.kind !== "failed" || !outcome.headline) return { text: itemText(item), more: null };
  const where = outcome.causeNode ? ` in ${outcome.causeNode}` : "";
  const again = outcome.transient
    ? `${/[.!?]$/u.test(outcome.headline) ? "" : "."} Running it again later will likely work.`
    : "";
  return {
    text: `${itemWorkflow(item) ?? "The run"} failed${where}: ${outcome.headline}${again}`,
    more: outcome.causeDetail || null,
  };
}

// Archon's own lines about an item (`queue.lines`, by ref): what it is and the
// commands that clear it. They are what the page shows for a kind of item it
// has no words for, so a kind a later Archon adds never draws an empty card.
export function itemLines(queue, item) {
  const lines = queue?.lines?.[item?.ref];
  return Array.isArray(lines) ? lines.filter((line) => typeof line === "string" && line) : [];
}

// Questions that offer the same choices, up to issue and other numbers, are
// one question asked several times, and the page answers them together. A
// question with no choices, or not in the message form, is never grouped.
export function questionGroupKey(item) {
  if (item?.kind !== "attention" || item.form !== "message") return null;
  const { choices } = questionParts(item.message);
  if (choices.length === 0) return null;
  const said = choices.map((choice) => choice.line.toLowerCase().replace(/#?\d+/gu, "#").replace(/\s+/gu, " "));
  return JSON.stringify([item.project?.key ?? "", itemWorkflow(item) ?? "", said]);
}

// The queue as groups of items that ask the same question, biggest first;
// items that share nothing stay one to a group, in queue order. An item Archon
// will not take an answer to from here (`queue.answerRefusals`) is never
// grouped, so a group's one tap never answers it.
export function questionGroups(items, queue = {}) {
  const groups = [];
  const byKey = new Map();
  for (const item of items) {
    const key = itemRefusal(queue, item) === null ? questionGroupKey(item) : null;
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
