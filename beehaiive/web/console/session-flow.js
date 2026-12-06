// A Claude Code session's steps as a flow, from the sessions API's agent
// detail. Steps of one sort in a row become one card (what it read, what it
// changed, the commands it ran), each subagent it launched is a card of its
// own, and its last reply ends the flow. Each prompt starts a new turn, so a
// long session reads one turn at a time.
import { plural } from "../format.js";

const READ = new Set(["Read", "NotebookRead"]);
const SEARCH = new Set(["Grep", "Glob", "LS", "ToolSearch"]);
const WEB = new Set(["WebFetch", "WebSearch"]);
const EDIT = new Set(["Edit", "Write", "MultiEdit", "NotebookEdit"]);
const RUN = new Set(["Bash", "PowerShell", "BashOutput", "KillShell", "Monitor"]);
// Keeping a plan says nothing about the work, so the flow leaves it out.
const PLANNING = /^(TodoWrite|Task(Create|Update|List|Get|Output|Stop)|mcp__.+__(update_plan|wrap_up))$/;
// More subagents than this side by side fold into one card that lists them.
const SIDE_BY_SIDE = 3;
const LINE_CHARS = 160;

const text = (value) => (typeof value === "string" ? value : "");
const clip = (value, size = LINE_CHARS) => {
  const line = text(value).trim().replace(/\s+/g, " ");
  return line.length > size ? `${line.slice(0, size - 3).trimEnd()}...` : line;
};
const fileName = (path) => text(path).split(/[\\/]/).filter(Boolean).at(-1) ?? "";
const list = (value) => (Array.isArray(value) ? value : []);
const searches = (n) => `${n} ${n === 1 ? "search" : "searches"}`;
const details = (steps) => steps.map((s) => clip(s.detail)).filter(Boolean);
const sentence = (parts) => {
  const joined = parts.filter(Boolean).join(", ");
  return joined.charAt(0).toUpperCase() + joined.slice(1);
};

// A step's sort: prompt, agent, read, edit, run, "mcp:<server>" or
// "tool:<name>". Steps of one sort in a row share a card.
function sortOf(step) {
  if (step.kind !== "tool") return step.kind;
  const name = text(step.name);
  if (READ.has(name) || SEARCH.has(name) || WEB.has(name)) return "read";
  if (EDIT.has(name)) return "edit";
  if (RUN.has(name)) return "run";
  if (name.startsWith("mcp__")) return `mcp:${name.split("__")[1]}`;
  return `tool:${name}`;
}

// What a card of each sort says: its name, and a line per step. The part
// of the sort after its colon comes as the second argument.
const DESCRIBE = {
  prompt: (steps) => ({ name: "Prompt", lines: details(steps).slice(0, 1) }),
  read(steps) {
    const count = (names) => steps.filter((s) => names.has(s.name)).length;
    const [read, found, web] = [count(READ), count(SEARCH), count(WEB)];
    const lines = steps.map((s) => (READ.has(s.name) ? fileName(s.detail) : clip(s.detail))).filter(Boolean);
    return {
      name: sentence([
        read && `read ${plural(read, "file")}`,
        found && searches(found),
        web && plural(web, "web lookup"),
      ]),
      lines,
    };
  },
  edit(steps) {
    const files = [...new Set(steps.map((s) => fileName(s.detail)).filter(Boolean))];
    return { name: `Changed ${plural(files.length || steps.length, "file")}`, lines: files };
  },
  run: (steps) => ({ name: `Ran ${plural(steps.length, "command")}`, lines: details(steps) }),
  mcp: (steps, server) => ({
    name: `${server}, ${plural(steps.length, "call")}`,
    lines: steps.map((s) =>
      [text(s.name).split("__").at(-1), s.detail === s.name ? "" : clip(s.detail)].filter(Boolean).join(": "),
    ),
  }),
  tool(steps, name) {
    if (name === "Skill")
      return {
        name: steps.length === 1 ? "Used a skill" : `Used ${plural(steps.length, "skill")}`,
        lines: details(steps),
      };
    return {
      name: steps.length === 1 ? name : `${name}, ${plural(steps.length, "call")}`,
      lines: details(steps).filter((d) => d !== name),
    };
  },
};

function describe(sort, steps) {
  const colon = sort.indexOf(":");
  return colon === -1 ? DESCRIBE[sort](steps) : DESCRIBE[sort.slice(0, colon)](steps, sort.slice(colon + 1));
}

const endOf = (step) =>
  Date.parse(step.started_at ?? "") + (typeof step.duration_s === "number" ? step.duration_s * 1000 : 0);

function wallMs(steps) {
  const start = Date.parse(steps[0].started_at ?? "");
  const end = Math.max(...steps.map(endOf).filter((n) => !Number.isNaN(n)));
  return Number.isNaN(start) || !Number.isFinite(end) ? null : Math.max(0, Math.round(end - start));
}

function failures(steps) {
  const failed = steps.filter((s) => s.status === "failed");
  if (!failed.length) return "";
  // A command's error goes on with its output; the first line says what failed.
  const first = clip(text(failed[0].error).split("\n").find((line) => line.trim()));
  const lead = steps.length === 1 ? "Failed" : `${failed.length} of ${steps.length} failed`;
  return first ? `${lead}: ${first}` : lead;
}

function card(id, rank, fields) {
  return {
    id,
    rank,
    kind: "tool",
    state: "completed",
    startedAt: null,
    durationMs: null,
    turns: null,
    cost: null,
    attempts: 0,
    sessionId: null,
    agentId: null,
    error: "",
    lines: [],
    ...fields,
  };
}

function phaseCard(slot, id, rank) {
  const { name, lines } = describe(slot.sort, slot.steps);
  const running = slot.steps.some((s) => s.status === "running");
  const kind = slot.sort.includes(":") ? "tool" : slot.sort;
  // A prompt arrives at once, so only the work after it has a duration.
  const durationMs = slot.sort === "prompt" ? null : wallMs(slot.steps);
  return card(id, rank, {
    name,
    kind,
    lines,
    state: running ? "running" : "completed",
    startedAt: slot.steps[0].started_at ?? null,
    durationMs,
    error: failures(slot.steps),
  });
}

// A group counts as failed only when every subagent in it failed; its card
// still says how many did.
const agentState = (steps) =>
  (steps.some((s) => s.status === "running")
    ? "running"
    : steps.every((s) => s.status === "failed")
      ? "failed"
      : "completed");
const agentName = (step, ctx) => clip(step.detail) || clip(ctx.children.get(step.child_agent_id)?.title) || "Subagent";

function agentCard(step, id, rank, ctx) {
  const child = ctx.children.get(step.child_agent_id);
  return card(id, rank, {
    name: agentName(step, ctx),
    kind: "agent",
    state: agentState([step]),
    startedAt: step.started_at ?? null,
    durationMs: typeof step.duration_s === "number" ? Math.round(step.duration_s * 1000) : null,
    sessionId: step.child_agent_id ? ctx.sessionId : null,
    agentId: step.child_agent_id ?? null,
    lines: [clip(child?.note)].filter(Boolean),
  });
}

// Many subagents at once: one card, a line per subagent linking its flow.
function agentsCard(steps, id, rank, ctx) {
  const lines = steps.map((s) =>
    (s.child_agent_id
      ? { text: agentName(s, ctx), sessionId: ctx.sessionId, agentId: s.child_agent_id }
      : agentName(s, ctx)),
  );
  const failed = steps.filter((s) => s.status === "failed").length;
  return card(id, rank, {
    name: `Ran ${plural(steps.length, "subagent")} side by side`,
    kind: "agent",
    state: agentState(steps),
    startedAt: steps[0].started_at ?? null,
    durationMs: wallMs(steps),
    lines,
    error: failed ? `${failed} of ${steps.length} failed` : "",
  });
}

function slotCards(slot, rank, ctx) {
  if (slot.sort !== "agent") return [phaseCard(slot, `s${rank}`, rank)];
  if (slot.steps.length > SIDE_BY_SIDE) return [agentsCard(slot.steps, `s${rank}`, rank, ctx)];
  return slot.steps.map((s, i) => agentCard(s, `s${rank}-${i}`, rank, ctx));
}

// A subagent that started before the ones just before it had all ended ran
// beside them.
const ranBeside = (step, steps) => Date.parse(step.started_at ?? "") < Math.max(...steps.map(endOf));

// Consecutive steps of one sort share a slot. Subagents share one only when
// they ran side by side, each still its own card.
function slots(steps) {
  const out = [];
  for (const step of steps) {
    if (PLANNING.test(text(step.name))) continue;
    const sort = sortOf(step);
    const last = out.at(-1);
    const joins = last?.sort === sort && sort !== "prompt" && (sort !== "agent" || ranBeside(step, last.steps));
    if (joins) last.steps.push(step);
    else out.push({ sort, steps: [step] });
  }
  return out;
}

function turnFlow(steps, ctx, reply) {
  const ranks = slots(steps).map((slot, rank) => slotCards(slot, rank, ctx));
  if (reply)
    ranks.push([card("reply", ranks.length, { name: "Last reply", kind: "reply", lines: [clip(reply, 400)] })]);
  const edges = ranks
    .slice(1)
    .flatMap((row, i) => ranks[i].flatMap((a) => row.map((b) => ({ from: a.id, to: b.id }))));
  return { cards: ranks.flat(), edges, stubs: [], hidden: 0 };
}

// Each prompt starts a turn; steps cut off before their prompt form one too.
// A turn's number counts the prompts before it in the whole session, so it
// stays the same while the oldest steps fall out of the shown window:
// promptsBefore is how many prompts already fell out.
function byTurn(steps, promptsBefore) {
  const groups = [];
  let number = promptsBefore;
  for (const step of steps) {
    if (step.kind === "prompt" || !groups.length) {
      // Steps whose prompt fell out belong to that prompt's turn; with no
      // prompt before them at all, they are the first turn.
      number = step.kind === "prompt" ? number + 1 : Math.max(number, 1);
      groups.push({ number, steps: [] });
    }
    groups.at(-1).steps.push(step);
  }
  return groups;
}

// detail is one agent's reply from /api/sessions/{id}/agents/{agent}.
export function sessionFlow(detail, sessionId) {
  const data = detail ?? {};
  const steps = list(data.steps).filter((s) => s && typeof s === "object");
  const children = new Map(list(data.children).filter(Boolean).map((c) => [c.agent_id, c]));
  const ctx = { sessionId, children };
  // A reply while the agent still works is only what it said last, so it waits.
  const reply = data.status === "working" ? "" : text(data.result);
  const promptsBefore = Number.isInteger(data.prompts_before) && data.prompts_before > 0 ? data.prompts_before : 0;
  const groups = byTurn(steps, promptsBefore);
  const turns = groups.map((group, index) => {
    const flow = turnFlow(group.steps, ctx, index === groups.length - 1 ? reply : "");
    const state = flow.cards.some((c) => c.state === "running") ? "running" : "completed";
    return { iteration: group.number, state, cost: null, flow };
  });
  return { turns, shown: steps.length, total: typeof data.step_count === "number" ? data.step_count : steps.length };
}
