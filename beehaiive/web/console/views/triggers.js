// Trigger bindings and their schedules: the part of Archon its web UI leaves out.
// A binding file says which workflow `archon trigger fire` starts. Archon only
// installs schedules on macOS, so here each binding can get a Windows Task
// Scheduler task named Archon-<binding> that fires it on its interval.
import { actionButton, ago, el, notice, replace, section } from "../dom.js";
import { bindingFields, facts, label, workflowCache } from "../binding-fields.js";
import { bindingGroups, renderGroups, revealGroup } from "../binding-groups-panel.js";
import { BINDING_PRESETS, fireSummary, formatInterval, joinPath, presetBinding } from "../model.js";
import { restartPanel } from "./restart-panel.js";

const PRESET_LABELS = {
  "pbi-refine-queue": "PBI refine queue (every 30 min)",
  "pbi-build-queue": "PBI build queue (every 30 min)",
  "pbi-merge-queue": "PBI merge queue (every 30 min)",
  "pbi-discovery-queue": "PBI discovery queue (every 4 h)",
  "pbi-upkeep-queue": "PBI upkeep queue (daily)",
  "worktree-cleanup": "Worktree cleanup (every 6 h)",
  "daily-review": "Daily review of Archon runs (daily)",
  "build-queue": "SDLC pack build queue (every 30 min)",
  "merge-queue": "SDLC pack merge queue (every 30 min)",
  discoveries: "SDLC pack discoveries (every 4 h)",
};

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

// How a binding's newest fire went, or nothing when no receipt says.
function fireNotice(health) {
  const summary = fireSummary(health);
  if (!summary) return null;
  const when = health.receivedAt ? [" ", ago(health.receivedAt)] : null;
  const lead = summary.lead ? [summary.lead, when, ": "] : null;
  const tone = `notice ${summary.tone}`;
  return el("p", { class: tone }, lead, summary.detail);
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
    const PAUSED_TITLE = "Triggers are paused for a restart. Resume them first.";
    const pausedButton = (text) => el("button", { type: "button", disabled: true, title: PAUSED_TITLE }, text);

    // A task the pause turned off is marked held: Resume turns it back on.
    function taskFor(name) {
      const task = state.tasks.get(`Archon-${name}`) ?? null;
      const held = task?.state === "Disabled" && state.pause?.paused && state.pause.names.includes(name);
      return held ? { ...task, held: true } : task;
    }

    const switchBindings = (names, enabled) =>
      switchThenReload(ctx.api, loadBindings, names, enabled);
    const receiptRow = (receipt) => receiptItem(receipt, ctx.api);
    const groups = bindingGroups({
      card: bindingCard,
      taskFor,
      canSwitch: () => state.scheduling && !state.scheduleError,
      canEnable: () => !paused(),
      switchTo: switchBindings,
    });

    function switchButton(binding, task) {
      if (task.held) {
        return actionButton("Keep off", () => switchBindings([binding.name], false), {
          confirm: `Keep ${binding.name} off when the triggers resume? Its Windows task stays, disabled, until you enable it.`,
        });
      }
      if (task.state !== "Disabled") return actionButton("Disable", () => switchBindings([binding.name], false));
      if (paused()) return pausedButton("Enable");
      return actionButton("Enable", () => switchBindings([binding.name], true), { tone: "primary" });
    }

    function scheduleCell(binding) {
      if (!state.scheduling) return el("span", { class: "muted small" }, "Scheduling needs Windows.");
      const task = taskFor(binding.name);
      if (!task) {
        if (paused()) return el("span", { class: "muted small" }, "Resume the triggers to schedule it.");
        return actionButton("Schedule it", async () => (await ctx.api.installSchedule(binding.name), loadBindings()), {
          confirm: `Create the Windows task Archon-${binding.name}? It fires this binding ${formatInterval(binding.intervalSeconds)} while you are signed in.`,
          tone: "primary",
        });
      }
      const firing = task.state === "Ready" || task.state === "Running";
      return el(
        "div",
        { class: "schedule" },
        el("span", { class: `pill tone-${firing ? "running" : "paused"}`, title: task.held ? "Resume turns it back on." : null }, task.held ? "Paused" : task.state),
        task.nextRun && task.state !== "Disabled" ? el("span", { class: "small" }, " next ", new Date(task.nextRun).toLocaleTimeString()) : null,
        task.lastRun ? el("span", { class: "small muted" }, " last ", ago(task.lastRun), ` (result ${task.lastResult})`) : null,
        switchButton(binding, task),
        actionButton("Unschedule", async () => (await ctx.api.removeSchedule(binding.name), loadBindings()), {
          confirm: `Delete the Windows task Archon-${binding.name}? The binding file stays.`,
        }),
      );
    }

    // The card's facts, or in their place the same fields the New binding form
    // has, filled from the file. Saving keeps the name, ids and run-as user.
    function editForm(binding, close) {
      const settings = bindingFields(page, { self: binding.name, selfPath: () => binding.path });
      settings.fill(binding);
      const save = actionButton(
        "Save changes",
        async () => {
          const changes = settings.read();
          const updated = ctx.api.updateBinding(binding.name, changes);
          const { rescheduled, warning } = await updated;
          state.saved = { name: binding.name, rescheduled, warning };
          // A new folder moves the binding to another project; show it there.
          revealGroup(groups, changes.cwd);
          await loadBindings();
        },
        { tone: "primary" },
      );
      return el(
        "div",
        { class: "binding-form" },
        settings.labels(),
        el(
          "p",
          { class: "muted small" },
          "The name, binding id and run-as user stay. The next fire reads the saved file. A new interval or folder also reinstalls its Windows task.",
        ),
        el("div", { class: "row" }, save, el("button", { type: "button", onclick: close }, "Cancel")),
      );
    }

    // A save Archon may still refuse comes with a warning, shown until the next reload.
    function savedNotice(binding) {
      if (state.saved?.name !== binding.name) return null;
      const { rescheduled, warning } = state.saved;
      state.saved = null;
      return [
        notice(rescheduled ? `Saved. Its Windows task now fires ${formatInterval(binding.intervalSeconds)}.` : "Saved."),
        warning ? notice(warning, "error") : null,
      ];
    }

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

    function fireButton(binding, output) {
      if (paused()) return pausedButton("Fire now");
      return actionButton(
        "Fire now",
        async () => {
          replace(output, notice("Firing..."));
          const result = await ctx.api.fire(binding.name);
          replace(output, el("pre", { class: `inline ${result.ok ? "" : "error"}` }, result.output || (result.ok ? "Fired." : `Exit ${result.code}`)));
          loadReceipts();
          loadHealth();
        },
        { confirm: `Fire ${binding.name} now? It starts ${binding.workflow} the same way its schedule would.` },
      );
    }

    function bindingCard(binding) {
      const output = el("div", {});
      const fired = el("div", {});
      state.fireSlots.set(binding.name, fired);
      const body = el("div", {}, binding.error ? notice(binding.error, "error") : facts(binding));
      const edit = binding.error
        ? null
        : el(
            "button",
            {
              type: "button",
              onclick: () => {
                edit.hidden = true;
                replace(
                  body,
                  editForm(binding, () => {
                    edit.hidden = false;
                    replace(body, facts(binding));
                  }),
                );
              },
            },
            "Edit",
          );
      return el(
        "article",
        { class: "panel binding" },
        el(
          "header",
          { class: "item-head" },
          el("strong", {}, binding.name),
          binding.workflow ? el("code", {}, binding.workflow) : null,
          el("span", { class: "muted small" }, formatInterval(binding.intervalSeconds)),
        ),
        savedNotice(binding),
        fired,
        body,
        el(
          "div",
          { class: "row" },
          edit,
          fireButton(binding, output),
          scheduleCell(binding),
          actionButton("Delete", async () => (await ctx.api.deleteBinding(binding.name), loadBindings()), {
            confirm: `Delete the binding ${binding.name}? Its file goes, and so does its Windows task if it has one. Archon keeps the history of past fires.`,
            tone: "danger",
          }),
        ),
        output,
      );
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
        replace(receiptList, rows.length ? el("ul", { class: "receipts" }, rows.map(receiptRow)) : notice("No trigger has fired yet."));
      } catch (error) {
        replace(receiptList, notice(error.message, "error"));
      }
    }

    function renderForm() {
      const preset = el(
        "select",
        { "aria-label": "Preset" },
        Object.keys(BINDING_PRESETS).map((k) => el("option", { value: k }, PRESET_LABELS[k])),
        el("option", { value: "" }, "Custom"),
      );
      const name = el("input", { type: "text", required: true });
      const selfPath = () => (name.value.trim() ? joinPath(state.directory, `${name.value.trim()}.json`) : "");
      const settings = bindingFields(page, { self: null, selfPath, onProject: (project) => apply(project) });

      // A preset fills every field for the chosen project; Custom leaves them.
      function apply(project) {
        if (!preset.value || !project) return false;
        const hostId = settings.fields.hostId.value.trim() || "local";
        const filled = presetBinding(preset.value, { project, directory: state.directory, hostId });
        name.value = filled.name;
        settings.fill(filled, { picked: false });
        return true;
      }

      name.addEventListener("input", () => settings.renamed());
      preset.addEventListener("change", () => apply(settings.project()));
      const first = page.projects.find((p) => p.id === params.project) ?? page.projects[0] ?? null;
      if (!apply(first)) settings.fill({ cwd: first?.default_cwd ?? "", hostId: "local" }, { picked: false });

      const save = actionButton(
        "Save binding",
        async () => {
          if (!state.identity?.runAsUserId) throw new Error("archon trigger whoami did not give a user id.");
          const body = settings.read();
          const { binding, warning } = await ctx.api.createBinding({ ...body, name: name.value.trim(), runAsUserId: state.identity.runAsUserId });
          state.saved = { name: binding.name, rescheduled: false, warning };
          revealGroup(groups, body.cwd);
          await loadBindings();
          renderForm();
        },
        { tone: "primary" },
      );
      replace(
        formSlot,
        el(
          "div",
          { class: "binding-form" },
          label("Preset", preset, "Fills the fields with that workflow's usual settings. Change anything before saving."),
          label("Name", name, "The file name and the binding id."),
          settings.labels(),
          el("p", { class: "muted small" }, "Runs as ", el("code", {}, state.identity?.runAsUserId ?? "unknown"), state.identity?.cliIdentity ? ` (${state.identity.cliIdentity})` : ""),
          el(
            "p",
            { class: "muted small" },
            "The PBI queues need gh signed in with push access, and quality-guard installed for build and merge. The SDLC pack's queues need its forge check to pass, a maintainers.json on the default branch and CI. Run each queue once by hand before you schedule it.",
          ),
          el("div", { class: "row" }, save),
        ),
      );
    }

    Promise.all([ctx.api.projects().catch(() => []), ctx.api.identity().catch(() => ({ identity: null }))]).then(([projects, who]) => {
      page.projects = Array.isArray(projects) ? projects : [];
      state.identity = who.identity;
      loadBindings().then(renderForm);
    });
    loadReceipts();
    return () => restart.stop();
  },
};
