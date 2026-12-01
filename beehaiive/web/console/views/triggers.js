// Trigger bindings and their schedules: the part of Archon its web UI leaves out.
// A binding file says which workflow `archon trigger fire` starts. Archon only
// installs schedules on macOS, so here each binding can get a Windows Task
// Scheduler task named Archon-<binding> that fires it on its interval.
import { actionButton, ago, el, notice, replace, section } from "../dom.js";
import { workflowCache } from "../binding-fields.js";
import { bindingGroups, renderGroups, revealGroup } from "../binding-groups-panel.js";
import { bindingCards, fireNotice } from "./binding-card.js";
import { newBindingForm } from "./binding-new.js";
import { restartPanel } from "./restart-panel.js";

// Turn the named bindings' tasks on or off in one request. The list reloads
// even when the request fails, since an earlier batch may have switched
// already. The alert names each binding that did not switch.
async function switchThenReload(api, reload, names, enabled) {
  let results = [];
  try {
    ({ results } = await api.switchSchedules(names, enabled));
  } finally {
    await reload();
  }
  const failed = (results ?? []).filter((result) => result.error);
  if (!failed.length) return;
  const lines = failed.map((result) => `${result.name}: ${result.error}`);
  throw new Error(lines.join("\n"));
}

// Archon 0.14's `trigger list` rows: { id, sourceInstanceId, deliveryId,
// outcome, reason, receivedAt }. A row without an id still shows as raw JSON.
function receiptItem(receipt, api) {
  const id = typeof receipt?.id === "string" ? receipt.id : null;
  const detail = el("div", {});
  const inspect = async () => {
    const shown = await api.receipt(id);
    const text = shown.text ?? JSON.stringify(shown.receipt, null, 2);
    replace(detail, el("pre", { class: "json" }, text));
  };
  const source = receipt?.sourceInstanceId;
  const when = receipt?.receivedAt;
  return el(
    "li",
    {},
    el(
      "div",
      { class: "item-head" },
      el("code", {}, id ? id.slice(0, 8) : "receipt"),
      receipt?.outcome ? el("span", { class: "pill" }, receipt.outcome) : null,
      source ? el("span", {}, source) : null,
      when ? el("span", { class: "muted small" }, ago(when)) : null,
      id ? actionButton("Inspect", inspect) : null,
    ),
    receipt?.reason ? el("p", { class: "muted small" }, receipt.reason) : null,
    id ? null : el("pre", { class: "inline" }, JSON.stringify(receipt)),
    detail,
  );
}

export default {
  id: "triggers",
  title: "Triggers",
  nav: true,
  match: (path) => (path === "/triggers" ? {} : null),
  mount(root, params, ctx) {
    // saved: the binding a save just wrote, so its reloaded card can say so.
    // fireSlots: each card's place for how its newest fire went, by binding name.
    const state = {
      directory: "",
      bindings: [],
      tasks: new Map(),
      scheduling: true,
      scheduleError: null,
      // The pause for a restart ({ paused, names, since }), or null while
      // unknown. While paused nothing may be enabled, scheduled or fired.
      pause: null,
      identity: null,
      defaultHome: true,
      saved: null,
      fireSlots: new Map(),
    };
    // What the binding forms choose from.
    const page = { projects: [], bindings: [], workflowsFor: workflowCache(ctx.api) };
    const healthNote = el("div", {});
    const bindingList = el("div", {});
    const formSlot = el("div", {});
    const receiptList = el("div", {});
    const restart = restartPanel(ctx, { onChange: () => loadBindings() });
    replace(
      root,
      el(
        "div",
        { class: "page-head" },
        el("h1", {}, "Triggers and schedules"),
        el(
          "p",
          { class: "muted" },
          "A binding is a JSON file that tells archon trigger fire which workflow to start, where and as whom. ",
          "On Windows a scheduled task named Archon-<binding> fires it on its interval.",
        ),
      ),
      section("Restart safely", restart.root),
      section("Bindings", healthNote, bindingList),
      section("New binding", formSlot),
      section("Recent trigger receipts", receiptList),
    );

    // Unknown counts as paused, so nothing starts behind a pause the page could not read.
    const paused = () => state.pause?.paused !== false;

    // A task the pause turned off is marked held: Resume turns it back on.
    function taskFor(name) {
      const task = state.tasks.get(`Archon-${name}`) ?? null;
      const held = task?.state === "Disabled" && state.pause?.paused && state.pause.names.includes(name);
      return held ? { ...task, held: true } : task;
    }

    const view = {
      state,
      paused,
      taskFor,
      switchTo: (names, enabled) => switchThenReload(ctx.api, loadBindings, names, enabled),
      reload: () => loadBindings(),
      fired: () => (loadReceipts(), loadHealth()),
      reveal: (cwd) => revealGroup(groups, cwd),
    };
    const groups = bindingGroups({
      card: bindingCards(ctx, page, view),
      taskFor,
      canSwitch: () => state.scheduling && !state.scheduleError,
      canEnable: () => !paused(),
      switchTo: view.switchTo,
    });

    // Each receipt takes Archon about a second to read, so the cards show first
    // and fill in how their last fire went when that arrives.
    async function loadHealth() {
      const slots = state.fireSlots;
      try {
        const { bindings } = await ctx.api.triggerHealth();
        if (state.fireSlots !== slots) return;
        replace(healthNote);
        for (const [name, slot] of slots) replace(slot, fireNotice(bindings?.[name]));
      } catch (error) {
        if (state.fireSlots === slots) replace(healthNote, notice(`How the last fires went is unknown: ${error.message}`, "error"));
      }
    }

    async function loadBindings() {
      try {
        const [listing, schedules, pause] = await Promise.all([
          ctx.api.bindings(),
          ctx.api.schedules().catch((error) => ({ supported: true, error })),
          ctx.api.pauseStatus().catch(() => null),
        ]);
        state.directory = listing.directory;
        state.bindings = listing.bindings ?? [];
        page.bindings = state.bindings;
        state.defaultHome = listing.defaultHome !== false;
        state.scheduling = schedules.supported !== false;
        state.scheduleError = schedules.error ?? null;
        const tasks = schedules.tasks ?? [];
        state.tasks = new Map(tasks.map((t) => [t.name, t]));
        state.pause = pause;
        state.fireSlots = new Map();
        restart.show({ tasks: schedules.error ? null : tasks, tasksError: schedules.error?.message ?? null, pause });
        replace(
          bindingList,
          schedules.error ? notice(`Task Scheduler: ${schedules.error.message}`, "error") : null,
          pause ? null : notice("BeeHAIve could not read whether triggers are paused, so enabling and firing wait until it can.", "error"),
          state.defaultHome ? null : notice("ARCHON_HOME is not the default. Scheduled tasks run archon with the default home.", "error"),
          state.bindings.length
            ? renderGroups(groups, state.bindings, page.projects)
            : notice(`No bindings yet. They live in ${state.directory}.`),
        );
        if (state.bindings.length) loadHealth();
        // A pause, a resume or a Keep off changes what every page's banner says.
        ctx.refreshTriggers();
      } catch (error) {
        replace(bindingList, notice(error.message, "error"));
      }
    }

    async function loadReceipts() {
      try {
        const { receipts } = await ctx.api.receipts(25);
        const rows = Array.isArray(receipts) ? receipts : [];
        replace(receiptList, rows.length ? el("ul", { class: "receipts" }, rows.map((row) => receiptItem(row, ctx.api))) : notice("No trigger has fired yet."));
      } catch (error) {
        replace(receiptList, notice(error.message, "error"));
      }
    }

    Promise.all([ctx.api.projects().catch(() => []), ctx.api.identity().catch(() => ({ identity: null }))]).then(([projects, who]) => {
      page.projects = Array.isArray(projects) ? projects : [];
      state.identity = who.identity;
      loadBindings().then(() => newBindingForm(ctx, page, formSlot, view, params.project));
    });
    loadReceipts();
    return () => restart.stop();
  },
};
