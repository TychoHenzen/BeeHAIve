// A run as a flowchart: the steps that ran in each scope (the run's top level,
// or one round of a loop), the arrows between them and the branches not
// taken. Pure, so node --test covers every rule (tests/console-run-graph.test.mjs).
//
// The run decides which steps exist and how each ended: run.nodes for its top
// level, run.loop_rounds for every round (run.nodes keeps only a loop's last
// round). Its node events add each step's kind, its agent session and cost,
// and which included workflow it came from. The workflow definitions add only
// the arrows, read from each step's depends_on.
import { layoutFlow } from "./flow-layout.js";

const pathKey = (path) => (Array.isArray(path) ? path : []).map((p) => `${p?.groupId}#${p?.iteration}`).join("/");
const localId = (step) => String(step ?? "").split(".").at(-1);
const num = (value) => (typeof value === "number" && Number.isFinite(value) ? value : null);
const text = (value) => (typeof value === "string" && value ? value : null);
const list = (value) => (Array.isArray(value) ? value : []);
const ENDS = new Set(["node_completed", "node_failed"]);

// "$pick.output.owner == 'refine'" reads as "pick.owner == 'refine'".
export const readableCondition = (expr) => String(expr ?? "").replace(/\$([\w-]+)\.output\./g, "$1.").trim();

// The workflows whose definitions draw this run's arrows: its own and every
// workflow it included.
export function workflowsNeeded(run, events) {
  const names = new Set([text(run?.workflow_name)].filter(Boolean));
  for (const event of list(events)) {
    const name = text(event?.data?.node?.composed?.workflow);
    if (name) names.add(name);
  }
  return [...names];
}

// Reads the definitions this run needs into `definitions` (name to
// definition), through api.workflow, which answers Archon's
// GET /workflows/<name> as {workflow, ...}. A workflow Archon does not have
// (404) is kept as null, so it is not asked for again. Any other failure
// leaves the name out, so the next refresh tries it again.
// ASSUMPTION: the project's definition today still matches the one this run
// used. Archon keeps each run's own copy but its API does not serve it; a
// step a newer definition dropped just follows the step before it.
export async function readDefinitions(api, definitions, run, events) {
  const cwd = run?.metadata?.workflow_source?.origin ?? run?.working_path;
  const missing = workflowsNeeded(run, events).filter((name) => !definitions.has(name));
  await Promise.all(
    missing.map(async (name) => {
      try {
        const reply = await api.workflow(name, cwd);
        definitions.set(name, reply?.workflow ?? null);
      } catch (error) {
        if (error?.status === 404) definitions.set(name, null);
      }
    }),
  );
}

// Each step's events in each scope, keyed "<loop path>|<step id>".
function indexEvents(events) {
  const index = new Map();
  for (const event of list(events).filter((e) => e?.data).sort((a, b) => a.event_order - b.event_order)) {
    const data = event.data;
    if (!data?.node || !String(event.event_type).startsWith("node_")) continue;
    const key = `${pathKey(data.invocation?.loopPath)}|${text(data.node.id) ?? localId(event.step_name)}`;
    const seen = index.get(key) ?? {
      order: event.event_order,
      node: data.node,
      starts: 0,
      started: null,
      end: null,
      skip: null,
    };
    if (event.event_type === "node_started") {
      seen.starts += 1;
      seen.started ??= data;
    } else if (ENDS.has(event.event_type)) seen.end = data;
    else if (event.event_type === "node_skipped") seen.skip = data;
    index.set(key, seen);
  }
  return index;
}

function flatten(nodes, into = new Map()) {
  for (const node of list(nodes)) {
    if (!text(node?.id)) continue;
    into.set(node.id, node);
    flatten(node.loop_group?.nodes, into);
  }
  return into;
}

// Which definition a step came from: an included workflow's step names it in
// its events, any other step belongs to the run's own workflow.
function identity(seen, workflow, id) {
  const composed = seen?.node?.composed;
  if (text(composed?.nodeId))
    return { workflow: composed.workflow, scope: list(composed.includes).join("/"), nodeId: composed.nodeId };
  return { workflow, scope: "", nodeId: id };
}

function errorText(row, end, cause) {
  if (cause?.node === row.id && cause.text) return cause.text;
  return end.failure_kind === "child_failed" ? "A step inside it failed" : "";
}

function card(row, path, rank, ctx) {
  const end = row.seen?.end ?? {};
  const state = row.member.state === "running" && !ctx.live ? "stopped" : String(row.member.state ?? "unknown");
  const kind = text(row.seen?.node?.kind) ?? "unknown";
  return {
    id: row.id,
    name: row.who.nodeId,
    kind,
    state,
    rank,
    startedAt: text(row.member.started_at) ?? text(row.seen?.started?.timing?.startedAt),
    durationMs: num(row.member.duration_ms) ?? num(end.duration_ms) ?? num(end.timing?.durationMs),
    attempts: row.seen?.starts ?? 0,
    sessionId: text(end.session_id),
    model: text(end.model),
    cost: num(end.cost_usd),
    turns: num(end.num_turns),
    error: state === "failed" ? errorText(row, end, ctx.cause) : null,
    rounds: kind === "loop_group" ? rounds(path, row.id, ctx) : null,
  };
}

const roundState = (flow) =>
  ["failed", "running", "stopped"].find((s) => flow.cards.some((c) => c.state === s)) ?? "completed";
// A loop's card already carries what its own rounds cost, so the round adds
// up only its own cards.
const roundCost = (flow) => flow.cards.reduce((sum, c) => (c.cost === null ? sum : (sum ?? 0) + c.cost), null);

function rounds(path, groupId, ctx) {
  const prefix = pathKey(path);
  return ctx.rounds
    .filter(
      (r) =>
        r.path.length === path.length + 1 &&
        r.path.at(-1)?.groupId === groupId &&
        pathKey(r.path.slice(0, -1)) === prefix,
    )
    .sort((a, b) => a.path.at(-1).iteration - b.path.at(-1).iteration)
    .map((r) => {
      const flow = scope(r.path, r.nodes, ctx);
      return { iteration: r.path.at(-1).iteration, state: roundState(flow), cost: roundCost(flow), flow };
    });
}

function scope(path, members, ctx) {
  const key = pathKey(path);
  const rows = members
    .filter((member) => text(member?.node_id))
    .map((member) => {
      const id = localId(member.node_id);
      const seen = ctx.index.get(`${key}|${id}`);
      const who = identity(seen, ctx.workflow, id);
      return { member, id, seen, who, def: ctx.defs.get(who.workflow)?.get(who.nodeId) };
    })
    .sort((a, b) => (a.seen?.order ?? Infinity) - (b.seen?.order ?? Infinity));
  const sibling = new Map(rows.map((row) => [`${row.who.workflow}|${row.who.scope}|${row.who.nodeId}`, row.id]));
  const items = rows.map((row, order) => {
    const skip = row.seen?.skip;
    const own = skip?.reason === "when_condition" || row.member.cause?.kind === "condition";
    return {
      id: row.id,
      name: row.who.nodeId,
      deps: row.def
        ? list(row.def.depends_on)
            .map((dep) => sibling.get(`${row.who.workflow}|${row.who.scope}|${dep}`))
            .filter(Boolean)
        : null,
      drawn: row.member.state !== "skipped",
      order,
      branch: own
        ? readableCondition(row.def?.when ?? skip?.expr ?? row.member.cause?.expr) || "its condition did not hold"
        : null,
    };
  });
  const layout = layoutFlow(items);
  const cards = rows
    .filter((row) => row.member.state !== "skipped")
    .map((row) => card(row, path, layout.rank.get(row.id), ctx));
  return {
    key,
    cards: cards.sort((a, b) => a.rank - b.rank),
    edges: layout.edges,
    stubs: layout.stubs,
    hidden: layout.hidden,
  };
}

// The round a loop opens on: the one running, else the last that failed,
// else the last that paid for a model, since a queue's last round is often
// the one that found nothing left to do.
export const openingRound = (rounds) =>
  rounds.findLast((r) => r.state === "running") ??
  rounds.findLast((r) => r.state === "failed") ??
  rounds.findLast((r) => r.cost) ??
  rounds.at(-1);

// definitions maps a workflow name to its definition, or to null when it
// could not be read; a step with no definition follows the step before it.
// cause is the run outcome's failure cause, {node, text}, shown on that card.
export function runFlow(run, events, definitions = new Map(), { live = false, cause = null } = {}) {
  const ctx = {
    index: indexEvents(events),
    workflow: text(run?.workflow_name) ?? "",
    defs: new Map([...definitions].map(([name, workflow]) => [name, flatten(workflow?.nodes)])),
    rounds: list(run?.loop_rounds).map((r) => ({ path: list(r?.loop_group_path), nodes: list(r?.nodes) })),
    live,
    cause,
  };
  const top = list(run?.nodes).filter((node) => text(node?.node_id) && !node.node_id.includes("."));
  return scope([], top, ctx);
}
