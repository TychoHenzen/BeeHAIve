// Trigger bindings and their schedules: the part of Archon its web UI leaves out.
// A binding file says which workflow `archon trigger fire` starts. Archon only
// installs schedules on macOS, so here each binding can get a Windows Task
// Scheduler task named Archon-<binding> that fires it on its interval.
import { actionButton, ago, el, link, notice, replace, section, short } from "../dom.js";
import { facts, label, settingFields } from "../binding-fields.js";
import {
  bindingGroups,
  renderGroups,
  revealGroup,
} from "../binding-groups-panel.js";
import {
  BINDING_PRESETS,
  fireSummary,
  formatInterval,
  joinPath,
  liveRunNote,
  presetBinding,
  quietStop,
  stopLines,
} from "../model.js";

const SELF_INPUT = { "build-queue": "build_queue_binding", "merge-queue": "merge_queue_binding" };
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

// The inputs text with each `key=` line set to `value`. A queue binding
// names its own file in its inputs, so that line follows the binding's name.
function withInput(text, key, value) {
  const set = (line) => (line.startsWith(`${key}=`) ? `${key}=${value}` : line);
  return text.split("\n").map(set).join("\n");
}

// Turn the named bindings' tasks on or off in one request. The list reloads
// even when the request fails, since an earlier batch may have switched
// already. `keep` sees the results first, so the reloaded cards can show
// them. The alert names each binding that did not switch.
async function switchThenReload(api, reload, names, enabled, keep) {
  let results = [];
  try {
    ({ results } = await api.switchSchedules(names, enabled));
    keep(results ?? [], enabled);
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
    // stops: by binding name, what its last unschedule or failed delete did,
    // kept until hidden so its live runs stay at hand.
    const state = {
      directory: "",
      bindings: [],
      tasks: new Map(),
      scheduling: true,
      scheduleError: null,
      identity: null,
      projects: [],
      defaultHome: true,
      saved: null,
      fireSlots: new Map(),
      stops: new Map(),
    };
    const healthNote = el("div", {});
    const bindingList = el("div", {});
    // What the last delete did, since its card is gone.
    const deletedSlot = el("div", {});
    const formSlot = el("div", {});
    const receiptList = el("div", {});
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
      section("Bindings", healthNote, deletedSlot, bindingList),
      section("New binding", formSlot),
      section("Recent trigger receipts", receiptList),
    );

    function taskFor(name) {
      return state.tasks.get(`Archon-${name}`) ?? null;
    }

    // A run the stopped binding started. Cancelling marks the run itself, so
    // the kept report shows it cancelled when the bindings redraw.
    function liveRun(run) {
      const row = el("li", {});
      const draw = () =>
        replace(
          row,
          link(`/runs/${run.id}`, el("code", {}, short(run.id))),
          run.workflow ? el("span", {}, run.workflow) : null,
          run.cancelled ? el("span", { class: "muted small" }, "Cancelled.") : el("span", { class: "small" }, liveRunNote(run)),
          run.startedAt ? el("span", { class: "muted small" }, "started ", ago(run.startedAt)) : null,
          run.cancelled
            ? null
            : actionButton(
                "Cancel run",
                async () => {
                  await ctx.api.cancel(run.id);
                  run.cancelled = true;
                  draw();
                },
                { confirm: `Cancel ${run.workflow ?? "this"} run ${short(run.id)}? It stops where it is.`, tone: "danger" },
              ),
        );
      draw();
      return row;
    }

    // report: { heading, tone, stop, retry }. Lists what was withdrawn, what
    // could not be, and the runs the binding started that are still live.
    function stopReport(report, hide) {
      const { stop } = report;
      const live = Array.isArray(stop?.live) ? stop.live : [];
      return el(
        "div",
        { class: "stop-report" },
        notice(report.heading, report.tone),
        stopLines(stop).map((line) => notice(line.text, line.tone)),
        live.length
          ? [
              el("p", { class: "notice" }, "Still live. Archon keeps these going until they end or you cancel them:"),
              el("ul", { class: "live-runs" }, live.map(liveRun)),
            ]
          : null,
        el(
          "div",
          { class: "row" },
          report.retry && !stop?.stopped ? actionButton("Try again", report.retry, { tone: "primary" }) : null,
          el("button", { type: "button", onclick: hide }, "Hide"),
        ),
      );
    }

    function cardReport(binding) {
      const report = state.stops.get(binding.name);
      if (!report) return null;
      const node = stopReport(report, () => {
        state.stops.delete(binding.name);
        node.remove();
      });
      return node;
    }

    // Removing the task stops new fires; the server then withdraws the
    // starts Archon still holds for the binding. Running it again is safe.
    async function unschedule(name) {
      const { removed, stop } = await ctx.api.removeSchedule(name);
      const heading = removed ? `Its Windows task Archon-${name} is gone.` : `It has no Windows task any more.`;
      state.stops.set(name, { heading, tone: "ok", stop, retry: () => unschedule(name) });
      await loadBindings();
    }

    // The server keeps the file when a queued start could not be withdrawn,
    // so the binding's card stays to say why and Delete can be tried again.
    async function deleteBinding(name) {
      try {
        const { stop } = await ctx.api.deleteBinding(name);
        state.stops.delete(name);
        const hide = () => replace(deletedSlot);
        replace(deletedSlot, stopReport({ heading: `Deleted ${name}.`, tone: "ok", stop, retry: null }, hide));
      } catch (error) {
        if (!error.data?.stop) throw error;
        const heading = "Not deleted. The binding file stays, so Delete can try again.";
        state.stops.set(name, { heading, tone: "error", stop: error.data.stop, retry: null });
      }
      await loadBindings();
    }

    // Disabling withdraws the starts Archon still has queued for each binding
    // it switched off. A single binding's report always shows. Disable all
    // keeps only the reports that say something, and opens their groups.
    // Enabling drops a kept report, since its task is back on.
    function keepSwitches(results, enabled) {
      const single = results.length === 1;
      for (const result of results) {
        if (enabled && !result.error) state.stops.delete(result.name);
        if (!result.stop || (!single && quietStop(result.stop))) continue;
        const heading =
          result.state === "Absent" ? "It has no Windows task." : `Its Windows task Archon-${result.name} is disabled.`;
        const retry = () => switchBindings([result.name], false);
        state.stops.set(result.name, { heading, tone: "ok", stop: result.stop, retry });
        const binding = state.bindings.find((each) => each.name === result.name);
        if (!single && binding) revealGroup(groups, binding.cwd);
      }
    }

    const switchBindings = (names, enabled) =>
      switchThenReload(ctx.api, loadBindings, names, enabled, keepSwitches);
    const receiptRow = (receipt) => receiptItem(receipt, ctx.api);
    const groups = bindingGroups({
      card: bindingCard,
      taskFor,
      canSwitch: () => state.scheduling && !state.scheduleError,
      switchTo: switchBindings,
    });

    function scheduleCell(binding) {
      if (!state.scheduling) return el("span", { class: "muted small" }, "Scheduling needs Windows.");
      const task = taskFor(binding.name);
      if (!task) {
        const install = async () => {
          await ctx.api.installSchedule(binding.name);
          // Its last stop report no longer holds: the task fires again.
          state.stops.delete(binding.name);
          await loadBindings();
        };
        return actionButton("Schedule it", install, {
          confirm: `Create the Windows task Archon-${binding.name}? It fires this binding ${formatInterval(binding.intervalSeconds)} while you are signed in.`,
          tone: "primary",
        });
      }
      const disabled = task.state === "Disabled";
      return el(
        "div",
        { class: "schedule" },
        el("span", { class: `pill tone-${task.state === "Ready" || task.state === "Running" ? "running" : "paused"}` }, task.state),
        task.nextRun ? el("span", { class: "small" }, " next ", new Date(task.nextRun).toLocaleTimeString()) : null,
        task.lastRun ? el("span", { class: "small muted" }, " last ", ago(task.lastRun), ` (result ${task.lastResult})`) : null,
        actionButton(
          disabled ? "Enable" : "Disable",
          () => switchBindings([binding.name], disabled),
          disabled
            ? { tone: "primary" }
            : {
                confirm: `Disable the Windows task Archon-${binding.name} and withdraw the starts Archon still has queued for it? The task keeps its interval and fires again once you enable it, but withdrawn starts do not come back. Runs it already started keep going, and the page lists them so you can cancel them.`,
              },
        ),
        actionButton("Unschedule", () => unschedule(binding.name), {
          confirm: `Delete the Windows task Archon-${binding.name} and withdraw the starts Archon still has queued for it? The binding file stays. Runs it already started keep going, and the page lists them so you can cancel them.`,
        }),
      );
    }

    // The card's facts, or in their place the same fields the New binding form
    // has, filled from the file. Saving keeps the name, ids and run-as user.
    function editForm(binding, close) {
      const settings = settingFields();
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

    function bindingCard(binding) {
      const output = el("div", {});
      const fired = el("div", {});
      state.fireSlots.set(binding.name, fired);
      const body = el("div", {}, binding.error ? notice(binding.error, "error") : facts(binding));
      const edit = binding.error
        ? null
        : el("button", {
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
          }, "Edit");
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
        cardReport(binding),
        fired,
        body,
        el(
          "div",
          { class: "row" },
          edit,
          actionButton(
            "Fire now",
            async () => {
              replace(output, notice("Firing..."));
              const result = await ctx.api.fire(binding.name);
              replace(output, el("pre", { class: `inline ${result.ok ? "" : "error"}` }, result.output || (result.ok ? "Fired." : `Exit ${result.code}`)));
              loadReceipts();
              loadHealth();
            },
            { confirm: `Fire ${binding.name} now? It starts ${binding.workflow} the same way its schedule would.` },
          ),
          scheduleCell(binding),
          actionButton("Delete", () => deleteBinding(binding.name), {
            confirm: `Delete the binding ${binding.name}? Its Windows task goes, the starts Archon still has queued for it are withdrawn, and then its file goes. Runs it already started keep going. Archon keeps the history of past fires.`,
            tone: "danger",
          }),
        ),
        output,
      );
    }

    async function loadBindings() {
      try {
        const [listing, schedules] = await Promise.all([ctx.api.bindings(), ctx.api.schedules().catch((error) => ({ supported: true, error }))]);
        state.directory = listing.directory;
        state.bindings = listing.bindings ?? [];
        state.defaultHome = listing.defaultHome !== false;
        state.scheduling = schedules.supported !== false;
        state.scheduleError = schedules.error ?? null;
        state.tasks = new Map((schedules.tasks ?? []).map((t) => [t.name, t]));
        state.fireSlots = new Map();
        replace(
          bindingList,
          schedules.error ? notice(`Task Scheduler: ${schedules.error.message}`, "error") : null,
          state.defaultHome ? null : notice("ARCHON_HOME is not the default. Scheduled tasks run archon with the default home.", "error"),
          state.bindings.length
            ? renderGroups(groups, state.bindings, state.projects)
            : notice(`No bindings yet. They live in ${state.directory}.`),
        );
        if (state.bindings.length) loadHealth();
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
      const project = el("select", { "aria-label": "Project" }, state.projects.map((p) => el("option", { value: p.id, selected: p.id === params.project }, p.name)));
      const preset = el(
        "select",
        { "aria-label": "Preset" },
        Object.keys(BINDING_PRESETS).map((k) => el("option", { value: k }, PRESET_LABELS[k])),
        el("option", { value: "" }, "Custom"),
      );
      const settings = settingFields();
      const fields = { ...settings.fields, name: el("input", { type: "text", required: true }) };

      function apply() {
        const chosen = state.projects.find((p) => p.id === project.value);
        if (!preset.value || !chosen) return;
        const filled = presetBinding(preset.value, { project: chosen, directory: state.directory, hostId: fields.hostId.value || "local" });
        fields.name.value = filled.name;
        settings.fill(filled);
      }

      fields.name.addEventListener("input", () => {
        const key = SELF_INPUT[preset.value];
        const file = joinPath(state.directory, `${fields.name.value}.json`);
        if (key) fields.inputs.value = withInput(fields.inputs.value, key, file);
      });
      project.addEventListener("change", apply);
      preset.addEventListener("change", apply);
      apply();

      const save = actionButton(
        "Save binding",
        async () => {
          if (!state.identity?.runAsUserId) throw new Error("archon trigger whoami did not give a user id.");
          const { binding, warning } = await ctx.api.createBinding({ ...settings.read(), name: fields.name.value, runAsUserId: state.identity.runAsUserId });
          state.saved = { name: binding.name, rescheduled: false, warning };
          revealGroup(groups, fields.cwd.value);
          await loadBindings();
        },
        { tone: "primary" },
      );
      replace(
        formSlot,
        el(
          "div",
          { class: "binding-form" },
          label("Project", project),
          label("Preset", preset, "Fills the fields with that workflow's usual settings. Change anything before saving."),
          label("Name", fields.name, "The file name and the binding id."),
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
      state.projects = Array.isArray(projects) ? projects : [];
      state.identity = who.identity;
      loadBindings().then(renderForm);
    });
    loadReceipts();
    return () => {};
  },
};
