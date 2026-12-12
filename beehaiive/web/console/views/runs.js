// Every run across every project, filtered by status, project and text. Each
// finished run says what it did, and runs of idle checks fold into one row.
import { formatCost } from "../../format.js";
import { ago, el, linkedText, notice, replace, runDuration, short } from "../dom.js";
import { attentionText, needsPerson, questionParts, STATUS_FILTERS } from "../model.js";
import {
  batches,
  extraIssue,
  foldIdle,
  idleSummary,
  outcomeBadge,
  outcomeLine,
  outcomeOf,
  outcomesToRead,
  repositoryUrl,
} from "../run-outcomes.js";
import { runIcon } from "../run-summary.js";
import { LIVE_REFRESH_MS, throttled } from "../throttle.js";

const PAGE = 100;
const POLL_MS = 15000;

export default {
  id: "runs",
  title: "Runs",
  nav: true,
  match: (path) => (path === "/runs" ? {} : null),
  mount(root, _params, ctx) {
    const state = {
      status: "all",
      search: "",
      project: "",
      limit: PAGE,
      projects: [],
      runs: [],
      fold: true,
      open: new Set(),
    };
    const outcomes = {};
    const chips = el("div", { class: "chips", role: "group", "aria-label": "Status" });
    const search = el(
      "input",
      { type: "search", placeholder: "Search workflow, project, run id...", "aria-label": "Search runs" },
    );
    const projectSelect = el("select", { "aria-label": "Project" });
    const foldToggle = el("input", { type: "checkbox", checked: true });
    foldToggle.addEventListener("change", () => {
      state.fold = foldToggle.checked;
      render();
    });
    const list = el("div", { class: "run-list", "aria-live": "polite" });
    const more = el("div", { class: "more" });
    replace(
      root,
      el(
        "div",
        { class: "page-head" },
        el("h1", {}, "Runs"),
        el(
          "div",
          { class: "filters" },
          chips,
          projectSelect,
          search,
          el("label", { class: "toggle small" }, foldToggle, " Fold idle checks"),
        ),
      ),
      list,
      more,
    );

    let searchTimer = null;
    search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.search = search.value.trim();
        state.limit = PAGE;
        load();
      }, 250);
    });
    projectSelect.addEventListener("change", () => {
      state.project = projectSelect.value;
      state.limit = PAGE;
      load();
    });

    function renderChips(counts) {
      replace(
        chips,
        STATUS_FILTERS.map((status) =>
          el(
            "button",
            {
              type: "button",
              class: `chip${state.status === status ? " active" : ""}`,
              "aria-pressed": state.status === status ? "true" : "false",
              onclick: () => {
                state.status = status;
                state.limit = PAGE;
                load();
              },
            },
            status,
            el("span", { class: "count" }, String(counts?.[status] ?? 0)),
          ),
        ),
      );
    }

    function renderProjects() {
      replace(
        projectSelect,
        el("option", { value: "" }, "All projects"),
        state.projects.map((p) => el("option", { value: p.id, selected: p.id === state.project }, p.name)),
      );
    }

    function outcomeText(run, outcome) {
      const line = outcomeLine(outcome);
      if (!line) return null;
      const repo = repositoryUrl(run.codebase_name);
      const extra = extraIssue(outcome);
      return el(
        "div",
        { class: `run-outcome tone-${line.tone}` },
        linkedText(line.text, repo),
        extra && repo ? [" ", linkedText(`#${extra}`, repo)] : null,
        line.tone === "transient" ? el("span", { class: "pill tone-transient small" }, "network") : null,
      );
    }

    function row(run, outcome) {
      // The list shows the question's first sentence; the run page shows all of it.
      const attention = needsPerson(run.attention)
        ? el("div", { class: "run-attention" }, questionParts(attentionText(run.attention)).headline)
        : null;
      const { tone, label } = outcomeBadge(run, outcome);
      const spent = [runDuration(run), formatCost(run.metadata?.total_cost_usd)].filter(Boolean).join(", ");
      return el(
        "a",
        { class: `run-row kind-${outcome?.kind ?? "unread"}`, href: `#/runs/${run.id}` },
        runIcon(tone),
        el(
          "div",
          { class: "run-main" },
          el(
            "div",
            { class: "run-title" },
            el("strong", {}, run.workflow_name),
            el("span", { class: `pill tone-${tone}` }, label),
            el("span", { class: "run-project" }, run.codebase_name ?? ""),
          ),
          outcomeText(run, outcome),
          attention,
          run.user_message ? el("div", { class: "run-message" }, run.user_message) : null,
        ),
        el(
          "div",
          { class: "run-meta" },
          ago(run.started_at),
          spent ? el("span", {}, spent) : null,
          el("code", {}, short(run.id)),
        ),
      );
    }

    // "1h 05m ago to 35m ago", or one time when both read the same.
    function span(oldest, newest) {
      const from = ago(oldest);
      const to = ago(newest);
      return from && from.textContent !== to.textContent ? [from, " to ", to] : to;
    }

    function idleRow(group) {
      // A new idle check joins a group at the top, so the group is known by
      // its oldest run, and an open group stays open as it grows.
      const key = group.runs.at(-1).id;
      const open = state.open.has(key);
      const { title, detail } = idleSummary(group.runs);
      const toggle = el(
        "button",
        {
          type: "button",
          class: "idle-fold",
          "aria-expanded": open ? "true" : "false",
          onclick: () => {
            if (open) state.open.delete(key);
            else state.open.add(key);
            render();
          },
        },
        el("span", { class: "pill tone-idle" }, title),
        el("span", { class: "muted small" }, detail),
        el("span", { class: "muted small idle-span" }, span(group.runs.at(-1).started_at, group.runs[0].started_at)),
      );
      return el(
        "div",
        { class: "idle-group" },
        toggle,
        open ? group.runs.map((run) => row(run, outcomeOf(run, outcomes))) : null,
      );
    }

    function render() {
      const entries = foldIdle(state.runs, outcomes, state.fold);
      replace(
        list,
        entries.length
          ? entries.map((entry) => (entry.type === "idle" ? idleRow(entry) : row(entry.run, entry.outcome)))
          : notice("No runs match."),
      );
    }

    // One read at a time: a run read twice at once costs Archon twice, and a
    // late reply could set a finished run back to active.
    let reading = false;
    async function readOutcomes() {
      if (reading) return;
      reading = true;
      try {
        for (const batch of batches(outcomesToRead(state.runs, outcomes))) {
          const reply = await ctx.api.outcomes(batch);
          Object.assign(outcomes, reply?.outcomes ?? {});
          render();
        }
      } catch {
        // Without outcomes the list still shows every run with its status.
      } finally {
        reading = false;
      }
    }

    let loading = false;
    async function load() {
      if (loading) return;
      loading = true;
      let listed = false;
      try {
        const page = await ctx.api.runs({
          status: state.status === "all" ? "" : state.status,
          search: state.search,
          codebaseId: state.project,
          limit: state.limit,
        });
        renderChips(page.counts);
        const runs = page.runs ?? [];
        state.runs = runs;
        render();
        replace(
          more,
          runs.length < (page.total ?? 0) && runs.length >= state.limit
            ? el("button", { type: "button", onclick: () => ((state.limit += PAGE), load()) }, "Show more")
            : null,
        );
        listed = true;
      } catch (error) {
        replace(list, notice(`Archon did not answer: ${error.message}`, "error"));
      } finally {
        loading = false;
      }
      // Reading outcomes draws the list again, which would hide the notice.
      if (listed) await readOutcomes();
    }

    ctx.api
      .projects()
      .then((projects) => {
        state.projects = Array.isArray(projects) ? projects : [];
        renderProjects();
      })
      .catch(() => renderProjects());
    renderChips({});
    load();
    const reader = throttled(() => load(), LIVE_REFRESH_MS);
    const unsubscribe = ctx.live.subscribe(reader.soon);
    const timer = setInterval(reader.soon, POLL_MS);
    return () => {
      reader.stop();
      unsubscribe();
      clearInterval(timer);
    };
  },
};
