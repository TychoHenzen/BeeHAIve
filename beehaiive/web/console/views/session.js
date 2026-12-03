// One Claude Code session, or one subagent in it, as a flow: what it read,
// changed and ran, the subagents it launched, and its last reply. A run's
// agent step links here, and so does each subagent's card.
import { formatAgo, formatDuration, formatTokens, plural } from "../../format.js";
import { el, notice, replace } from "../dom.js";
import { flowHost, roundPicker } from "../flow-panel.js";
import { flowChart } from "../flowchart.js";
import { openingRound } from "../run-graph.js";
import { sessionFlow } from "../session-flow.js";

// The sessions page reads its list every few seconds; this page does the
// same while the agent works.
const REFRESH_MS = 5000;
const LIVE = new Set(["working", "stalled"]);
const MISSING = "BeeHAIve found no transcript for this session or agent in Claude Code's projects folder on this machine.";

const enc = encodeURIComponent;

// A subagent's page leads back to its session; a session's to the runs.
function backLink({ session, agent }) {
  return agent ? el("a", { class: "back", href: `#/session/${enc(session)}` }, "The whole session") : el("a", { class: "back", href: "#/runs" }, "All runs");
}

// The meta line puts a dot between its spans, as the run page's does.
function headMeta(detail, { session, agent }) {
  const tokens = detail.tokens ?? {};
  const parts = [
    detail.agent_type,
    detail.model,
    detail.status,
    formatDuration(detail.duration_s),
    tokens.input || tokens.output ? `${formatTokens(tokens.input)} in, ${formatTokens(tokens.output)} out` : "",
    detail.started_at ? `started ${formatAgo(detail.started_at, Date.now())}` : "",
  ];
  const sessions = el("a", { href: `/sessions#session=${enc(session)}${agent ? `&agent=${enc(agent)}` : ""}` }, "Open on the Sessions page");
  return [...parts.filter(Boolean), sessions].map((part) => el("span", {}, part));
}

function pageHead(detail, where) {
  const title = detail.title || (where.agent ? "Subagent" : "Session");
  return [backLink(where), el("div", { class: "run-head-title" }, el("h1", {}, title)), el("p", { class: "run-head-meta muted" }, headMeta(detail, where))];
}

// The picked turn's chart, with the turn picker above it when there are more.
function turnView(flow, turn, choose) {
  const picker = flow.turns.length > 1 ? el("div", { class: "flow-rounds-head" }, el("h3", {}, plural(flow.turns.length, "turn")), roundPicker("Turns", flow.turns, turn, choose, "Turn")) : null;
  const cut = flow.total > flow.shown ? el("p", { class: "muted small flow-note" }, `Showing the last ${flow.shown} of ${flow.total} steps, so earlier turns are left out.`) : null;
  return [picker, flowChart(turn.flow, () => null, `turn ${turn.iteration}`), cut];
}

export default {
  id: "session",
  title: "Session",
  nav: false,
  match: (path) => {
    const m = path.match(/^\/session\/([A-Za-z0-9_-]+)(?:\/([A-Za-z0-9_-]+))?$/);
    return m ? { session: m[1], agent: m[2] ?? null } : null;
  },
  mount(root, where, ctx) {
    const head = el("div", { class: "page-head" });
    const host = flowHost();
    replace(root, head, el("section", { class: "panel" }, host.body));
    let picked = null;
    let timer = null;
    let stopped = false;
    let drawn = "";

    // The head shows the time so far, so it is drawn on every refresh; the
    // chart only when what it shows changed, so a reader's focus survives.
    function render(detail) {
      const flow = sessionFlow(detail, where.session);
      const turn = flow.turns.find((t) => t.iteration === picked) ?? openingRound(flow.turns);
      replace(head, pageHead(detail, where));
      const text = JSON.stringify([flow, turn?.iteration]);
      if (text === drawn) return;
      drawn = text;
      if (!turn) return host.show(notice("This session has no steps yet."));
      const choose = (t) => {
        picked = t.iteration;
        render(detail);
      };
      return host.show(turnView(flow, turn, choose));
    }

    async function load() {
      try {
        const detail = await ctx.api.sessionAgent(where.session, where.agent ?? where.session);
        if (stopped) return;
        render(detail);
        if (LIVE.has(detail.status)) timer = setTimeout(load, REFRESH_MS);
      } catch (error) {
        if (stopped) return;
        replace(head, backLink(where), el("h1", {}, "Session"), notice(error.status === 404 ? MISSING : error.message, "error"));
        host.show();
      }
    }

    load();
    return () => {
      stopped = true;
      clearTimeout(timer);
      host.stop();
    };
  },
};
