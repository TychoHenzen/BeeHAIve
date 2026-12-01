// Pure decisions the run page makes about a run's events and its agents'
// live activity. No DOM here, so node --test covers every rule
// (tests/activity-model.test.mjs).

// One line for a run event in the timeline.
export function eventLine(event) {
  const type = String(event?.event_type ?? "event").replaceAll("_", " ");
  const step = event?.step_name ? ` - ${event.step_name}` : "";
  const data = event?.data ?? {};
  const note = data.error ?? data.message ?? data.reason ?? data.status ?? "";
  return `${type}${step}${note ? `: ${String(note).slice(0, 200)}` : ""}`;
}

// Agent activity. Archon records each model session as provider events
// (GET /api/workflows/runs/<id>/provider-events?step=<node>): text and
// thinking in chunks, tool calls and their results, and subtasks. Each record
// is keyed by its attempt and its seq, which counts that attempt's events
// from 0. A loop runs a node once per pass, each pass its own attempt.

// The run's agent nodes, newest first, from its node events: run.nodes lists
// only the last pass of a loop, and only a node_started event says whether a
// node is an agent or a script. A node still running when the run is no
// longer live is "stopped".
export function agentNodes(events, runLive) {
  const nodes = new Map();
  for (const event of [...(events ?? [])].sort((a, b) => a.event_order - b.event_order)) {
    const step = event.step_name;
    if (event.event_type === "node_started" && step && event.data?.node?.kind === "agent") {
      nodes.delete(step);
      nodes.set(step, { step, state: "running" });
    } else if (nodes.has(step) && (event.event_type === "node_completed" || event.event_type === "node_failed")) {
      nodes.get(step).state = event.event_type === "node_completed" ? "completed" : "failed";
    }
  }
  return [...nodes.values()].reverse().map((node) => (node.state === "running" && !runLive ? { ...node, state: "stopped" } : node));
}

const recordKey = (record) => JSON.stringify([record.attemptId ?? null, record.seq]);

// Records merged without duplicates, attempts in the order first seen, each
// attempt's events by seq.
export function mergeActivity(held, incoming) {
  const attempts = [];
  const byKey = new Map();
  for (const record of [...held, ...incoming]) {
    if (!attempts.includes(record.attemptId ?? null)) attempts.push(record.attemptId ?? null);
    byKey.set(recordKey(record), record);
  }
  return [...byKey.values()].sort(
    (a, b) => attempts.indexOf(a.attemptId ?? null) - attempts.indexOf(b.attemptId ?? null) || a.seq - b.seq,
  );
}

// Where the next fetch starts: after the newest attempt's last event that
// follows an unbroken run of seq from 0. Archon commits these rows without
// waiting, so a later row can land before an earlier one; a cursor short of a
// gap fetches the gap again. null fetches everything.
export function activityCursor(records) {
  const attemptId = records.at(-1)?.attemptId;
  if (!attemptId) return null;
  let seq = -1;
  for (const record of records.filter((r) => r.attemptId === attemptId)) {
    if (record.seq !== seq + 1) break;
    seq = record.seq;
  }
  return seq < 0 ? null : { attemptId, seq };
}

const oneLine = (text, limit) => {
  const line = String(text ?? "").replace(/\s+/g, " ").trim();
  return line.length > limit ? `${line.slice(0, limit - 3)}...` : line;
};

// A session runs most commands as `cd "<its worktree>" && ...`; the cd says
// nothing the run page does not already show.
const LEADING_CD = /^cd\s+("[^"]*"|'[^']*'|\S+)\s*&&\s*/;

// What a tool call works on, in one line: the file, the command, the pattern.
export function toolDetail(input) {
  if (!input || typeof input !== "object") return "";
  const where = typeof input.path === "string" && input.pattern ? ` in ${input.path}` : "";
  const command = typeof input.command === "string" ? input.command.trim().replace(LEADING_CD, "") : undefined;
  const main = input.file_path ?? input.notebook_path ?? command ?? input.pattern ?? input.url ?? input.skill ?? input.description ?? input.query;
  return oneLine(typeof main === "string" ? `${main}${where}` : JSON.stringify(input), 200);
}

// The text a tool's recorded result holds. Archon keeps Claude's tool results
// as JSON: a shell gives stdout and stderr, a read gives file.content, a
// write or a search gives content, a file search gives filenames. Anything
// else is shown as recorded.
export function toolOutput(output) {
  if (output === undefined || output === null) return "";
  if (typeof output !== "string") return JSON.stringify(output, null, 2);
  let parsed = null;
  try {
    parsed = JSON.parse(output);
  } catch {
    return output;
  }
  if (!parsed || typeof parsed !== "object") return output;
  if (typeof parsed.stdout === "string") return [parsed.stdout, parsed.stderr].filter(Boolean).join("\n");
  if (typeof parsed.file?.content === "string") return parsed.file.content;
  if (typeof parsed.content === "string" && parsed.content) return parsed.content;
  if (Array.isArray(parsed.filenames)) return parsed.filenames.join("\n");
  return output;
}

const CHUNKS = { agent_message_chunk: "message", agent_thought_chunk: "thought" };
const QUIET = new Set(["heartbeat", "state_update"]);

// A node's records as what a person reads: text and thinking joined across
// chunks, each tool call with its result and its subtasks, and a marker
// between attempts when there are several. Every entry has a key that stays
// the same as more records arrive, so a page can keep what it drew.
export function activityEntries(records) {
  const entries = [];
  const tools = new Map();
  const tasks = new Map();
  const attempts = new Set();
  for (const { attemptId = null, seq, event } of records) {
    if (!attempts.has(attemptId)) {
      attempts.add(attemptId);
      entries.push({ key: `a:${attemptId}`, kind: "attempt", number: attempts.size });
    }
    const type = event?.type;
    const last = entries.at(-1);
    if (!type || QUIET.has(type)) continue;
    if (CHUNKS[type]) {
      if (last?.kind === CHUNKS[type]) last.text += event.text ?? "";
      else entries.push({ key: `m:${attemptId}:${seq}`, kind: CHUNKS[type], text: event.text ?? "" });
    } else if (type === "tool_call") {
      const tool = { key: `t:${event.toolCallId}`, kind: "tool", name: event.name ?? "tool", detail: toolDetail(event.rawInput), status: "running", output: "", subtasks: [] };
      tools.set(event.toolCallId, tool);
      entries.push(tool);
    } else if (type === "tool_call_update" && tools.has(event.toolCallId)) {
      const tool = tools.get(event.toolCallId);
      tool.status = event.status ?? tool.status;
      if (event.output !== undefined) tool.output = toolOutput(event.output);
    } else if (type === "subtask") {
      const text = `${event.description ?? event.taskType ?? "subtask"} (${event.status ?? "started"})`;
      const known = event.taskId ? tasks.get(event.taskId) : null;
      if (known) {
        known.text = text;
        continue;
      }
      const task = { key: `s:${event.taskId ?? `${attemptId}:${seq}`}`, kind: "note", text };
      if (event.taskId) tasks.set(event.taskId, task);
      const parent = tools.get(event.parentToolCallId);
      (parent ? parent.subtasks : entries).push(task);
    } else {
      entries.push({ key: `n:${attemptId}:${seq}`, kind: "note", text: type.replaceAll("_", " ") });
    }
  }
  return attempts.size > 1 ? entries : entries.filter((entry) => entry.kind !== "attempt");
}
