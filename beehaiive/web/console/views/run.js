// One run: what it did or is doing, what it needs, its steps as a flowchart,
// what its agent nodes did, its artifacts and events.
import { formatCost, formatTokens } from "../../format.js";
import { agentNodes } from "../activity-model.js";
import { activityPanel } from "../activity-panel.js";
import { attentionPanel } from "../attention-panel.js";
import { flowPanel } from "../flow-panel.js";
import { actionButton, ago, el, notice, replace, runDuration, section } from "../dom.js";
import { answerBody, eventLine, isLive, pauseKey, runActions, toIso } from "../model.js";
import { outcomeOf } from "../run-outcomes.js";
import { collapsible, outcomePanel, runHead } from "../run-summary.js";
import { LIVE_REFRESH_MS, throttled } from "../throttle.js";

const ACTION_LABELS = { cancel: "Cancel", resume: "Resume", abandon: "Abandon" };
const ACTION_QUESTIONS = {
  cancel: "Cancel this run? Its running nodes are stopped.",
  abandon: "Abandon this run? It is marked cancelled and its owner is stopped.",
  resume: "Resume this run from its completed nodes?",
};
const EVENTS_SHOWN = 150;

function facts(run, projectName) {
  const meta = run.metadata ?? {};
  const rows = [
    ["Project", projectName ?? run.codebase_name ?? run.codebase_id ?? ""],
    ["Started", ago(run.started_at)],
    ["Duration", runDuration(run)],
    ["Cost", formatCost(meta.total_cost_usd)],
    [
      "Tokens",
      meta.total_tokens_in
        ? `${formatTokens(meta.total_tokens_in)} in, ${formatTokens(meta.total_tokens_out)} out`
        : "",
    ],
    ["Worktree", run.working_path ? el("code", {}, run.working_path) : ""],
    ["Run id", el("code", {}, run.id)],
  ];
  return el(
    "dl",
    { class: "facts" },
    rows.filter(([, v]) => v !== "" && v !== null).map(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]),
  );
}

function events(list, open) {
  if (!list?.length) return null;
  const recent = [...list].sort((a, b) => b.event_order - a.event_order).filter((e) => e.event_type !== "node_skipped");
  return collapsible(
    open,
    "events",
    [el("h2", {}, "Events"), el("span", { class: "muted small" }, String(recent.length))],
    [
      el(
      "ol",
      { class: "events" },
      recent.slice(0, EVENTS_SHOWN).map((e) =>
        el(
          "li",
          {},
          el("time", { class: "muted small" }, new Date(toIso(e.created_at)).toLocaleTimeString()),
          " ",
          eventLine(e),
        ),
      ),
    ),
      recent.length > EVENTS_SHOWN
        ? el("p", { class: "muted small" }, `Showing the newest ${EVENTS_SHOWN} of ${recent.length}.`)
        : null,
    ],
    "panel",
  );
}

function artifacts(runId, files, ctx) {
  if (!files?.length) return null;
  const viewer = el("div", { class: "artifact-view" });
  const items = files.map((file) =>
    el(
      "li",
      {},
      el(
        "button",
        {
          type: "button",
          class: "linklike",
          onclick: async () => {
            replace(viewer, notice("Loading..."));
            try {
              const response = await fetch(ctx.api.artifactUrl(runId, file.path));
              const text = await response.text();
              replace(
                viewer,
                el("h3", {}, file.path),
                el("pre", { class: "json" }, text.length > 400000 ? `${text.slice(0, 400000)}\n...` : text),
              );
            } catch (error) {
              replace(viewer, notice(error.message, "error"));
            }
          },
        },
        file.path,
      ),
      el("span", { class: "muted small" }, ` ${Math.ceil((file.size ?? 0) / 1024)} KB`),
    ),
  );
  return section("Artifacts", el("ul", { class: "artifacts" }, items), viewer);
}

export default {
  id: "run",
  title: "Run",
  nav: false,
  match: (path) => {
    const m = path.match(/^\/runs\/([A-Za-z0-9_-]+)$/);
    return m ? { id: m[1] } : null;
  },
  mount(root, { id }, ctx) {
    const head = el("div", { class: "page-head" });
    // The panels that keep the reader's place (a half-typed answer, the
    // chart's scroll, the picked agent) stay on the page between refreshes,
    // because taking a node off the page drops its focus and its scroll. The
    // slots around them are drawn again on every refresh.
    const activity = activityPanel(id, ctx);
    const flow = flowPanel(ctx);
    const attentionSlot = el("div");
    const outcomeSlot = el("div");
    const restSlot = el("div");
    activity.node.hidden = true;
    replace(
      root,
      head,
      el("div", { class: "run-body" }, attentionSlot, outcomeSlot, flow.node, activity.node, restSlot),
    );
    // Which folded sections the reader opened, kept across refreshes.
    const open = new Set();
    const outcomes = {};
    let files = [];
    let filesFinal = false;
    let projectNames = null;
    let attentionKey = null;

    // One refresh at a time: a slow one that ended last would draw an older
    // run. A refresh asked for meanwhile runs once the current one ends.
    let loading = null;
    let again = false;
    function load() {
      if (loading) {
        again = true;
        return loading;
      }
      loading = (async () => {
        do {
          again = false;
          await refresh();
        } while (again);
        loading = null;
      })();
      return loading;
    }

    async function refresh() {
      try {
        const detail = await ctx.api.run(id);
        const run = detail.run;
        // A live run adds files as it goes, so the listing is read on every
        // refresh while it runs and once more after it ends. A failed read
        // keeps the last listing and is tried again on the next refresh.
        if (isLive(run) || !filesFinal) {
          const listing = await ctx.api.artifacts(id).catch(() => null);
          if (listing) {
            files = listing.files ?? [];
            filesFinal = !isLive(run);
          }
        }
        // An ended run's outcome is read once and kept while the run keeps the
        // status it was read under. Archon can still change a failed run:
        // resuming it runs it again, and abandoning it cancels it.
        let outcome = outcomeOf(run, outcomes);
        if (!isLive(run) && !outcome) {
          const reply = await ctx.api.outcomes([id]).catch(() => null);
          Object.assign(outcomes, reply?.outcomes ?? {});
          outcome = outcomeOf(run, outcomes);
        }
        // The run detail names its project only by id.
        if (projectNames === null) {
          const projects = await ctx.api.projects().catch(() => []);
          projectNames = new Map((Array.isArray(projects) ? projects : []).map((p) => [p.id, p.name]));
        }
        const actions = runActions(run).map((action) =>
          actionButton(
            ACTION_LABELS[action],
            async () => {
              await ctx.api[action](id);
              await load();
            },
            { confirm: ACTION_QUESTIONS[action], tone: action === "resume" ? "primary" : "danger" },
          ),
        );
        const projectName = projectNames.get(run.codebase_id);
        replace(head, runHead(run, outcome, { projectName, actions, open }));
        // Keep the same panel while the pause is the same one, so a refresh does
        // not wipe an answer that is half typed.
        const key = pauseKey(run.attention, run.metadata?.approval);
        if (key !== attentionKey) {
          attentionKey = key;
          replace(
            attentionSlot,
            key
              ? section(
                  "Needs you",
                  attentionPanel(
                    {
                      attention: run.attention,
                      send: (picked, text) => ctx.api.answer(id, answerBody(run.attention, picked, text)),
                      runId: id,
                      approval: run.metadata?.approval,
                    },
                    ctx,
                    () => (load(), ctx.refreshAttention()),
                  ),
                )
              : null,
          );
        }
        replace(outcomeSlot, outcomePanel(run, outcome, open));
        await flow.update(run, detail.events, { node: outcome?.causeNode, text: outcome?.headline });
        const agents = agentNodes(detail.events, isLive(run));
        activity.update(agents);
        activity.node.hidden = !agents.length;
        replace(
          restSlot,
          artifacts(id, files, ctx),
          events(detail.events, open),
          section("Details", facts(run, projectName)),
        );
      } catch (error) {
        replace(
          head,
          el("a", { class: "back", href: "#/runs" }, "All runs"),
          el("h1", {}, "Run"),
          notice(error.message, "error"),
        );
      }
    }

    load();
    // A working run reports events all the time; its page reads once per wait.
    const reader = throttled(() => load(), LIVE_REFRESH_MS);
    const unsubscribe = ctx.live.subscribe((runIds) => {
      if (!runIds.length || runIds.includes(id)) reader.soon();
    });
    return () => {
      reader.stop();
      unsubscribe();
      activity.stop();
      flow.stop();
    };
  },
};
