// Trigger bindings and their schedules: the part of Archon its web UI leaves out.
// A binding file says which workflow `archon trigger fire` starts. Archon only
// installs schedules on macOS, so here each binding can get a Windows Task
// Scheduler task named Archon-<binding> that fires it on its interval.
import { actionButton, ago, el, notice, replace, section } from "../dom.js";
import { BINDING_PRESETS, folderKey, formatInterval, groupBindings, joinPath, presetBinding, switchPlan, switchSummary } from "../model.js";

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

function parseInputs(text) {
  const inputs = {};
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const at = trimmed.indexOf("=");
    if (at <= 0) throw new Error(`"${trimmed}" is not name=value.`);
    inputs[trimmed.slice(0, at).trim()] = trimmed.slice(at + 1).trim();
  }
  return inputs;
}

function inputsText(inputs) {
  return Object.entries(inputs ?? {})
    .map(([k, v]) => `${k}=${v}`)
    .join("\n");
}

const count = (n) => (n === 1 ? "1 binding" : `${n} bindings`);

const label = (text, control, hint) =>
  el("label", { class: "field" }, el("span", {}, text), control, hint ? el("span", { class: "muted small" }, hint) : null);

// The controls a new binding and an edit share. fill() sets them from a
// binding's values; read() gives the request body without the name and user.
function settingFields() {
  const fields = {
    workflow: el("input", { type: "text", required: true }),
    cwd: el("input", { type: "text", required: true }),
    resource: el("input", { type: "text", required: true }),
    hostId: el("input", { type: "text", value: "local" }),
    minutes: el("input", { type: "number", min: "1", value: "30" }),
    overlap: el("select", {}, el("option", { value: "skip" }, "skip"), el("option", { value: "queue" }, "queue")),
    capacity: el("input", { type: "number", min: "1", max: "32", value: "1" }),
    isolation: el("select", {}, ["worktree", "default", "in-place"].map((kind) => el("option", { value: kind }, kind))),
    inputs: el("textarea", { rows: "5", spellcheck: "false" }),
  };
  return {
    fields,
    fill(values) {
      fields.workflow.value = values.workflow ?? "";
      fields.cwd.value = values.cwd ?? "";
      fields.resource.value = values.resource ?? "";
      fields.hostId.value = values.hostId ?? "local";
      fields.minutes.value = Number.isFinite(values.intervalSeconds) ? String(values.intervalSeconds / 60) : "30";
      fields.overlap.value = values.overlap ?? "skip";
      fields.capacity.value = String(values.capacity ?? 1);
      fields.isolation.value = values.isolation ?? "worktree";
      fields.inputs.value = inputsText(values.inputs);
    },
    read: () => ({
      workflow: fields.workflow.value,
      cwd: fields.cwd.value,
      resource: fields.resource.value,
      hostId: fields.hostId.value,
      intervalSeconds: Math.round(Number(fields.minutes.value) * 60),
      overlap: fields.overlap.value,
      capacity: Number(fields.capacity.value),
      isolation: fields.isolation.value,
      inputs: parseInputs(fields.inputs.value),
    }),
    labels: () => [
      label("Workflow", fields.workflow),
      label("Runs in", fields.cwd, "The folder the workflow starts in."),
      label("Resource", fields.resource, "Runs that share a resource share its capacity."),
      label("Every (minutes)", fields.minutes),
      label("Overlap", fields.overlap, "skip drops a start while the resource is full; queue waits for a slot."),
      label("Capacity", fields.capacity, "How many runs on this resource may run at once."),
      label("Isolation", fields.isolation, "worktree gives each run its own checkout; default uses the project's setting."),
      label("Host id", fields.hostId, "Names this machine to archon trigger drain."),
      label("Inputs", fields.inputs, "One name=value per line."),
    ],
  };
}

export default {
  id: "triggers",
  title: "Triggers",
  nav: true,
  match: (path) => (path === "/triggers" ? {} : null),
  mount(root, params, ctx) {
    // saved: the binding an edit just saved, so its reloaded card can say so.
    // open: the keys of the project groups shown expanded, kept across reloads.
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
      open: new Set(),
      grouped: false,
    };
    const bindingList = el("div", {});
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
      section("Bindings", bindingList),
      section("New binding", formSlot),
      section("Recent trigger receipts", receiptList),
    );

    function taskFor(name) {
      return state.tasks.get(`Archon-${name}`) ?? null;
    }

    // Turn the named bindings' tasks on or off in one request, then reload.
    // Any binding Task Scheduler would not switch is named in the alert.
    async function switchBindings(names, enabled) {
      const { results } = await ctx.api.switchSchedules(names, enabled);
      await loadBindings();
      const failed = (results ?? []).filter((result) => result.error);
      if (failed.length) throw new Error(failed.map((result) => `${result.name}: ${result.error}`).join("\n"));
    }

    function enableQuestion(plan, where) {
      const total = plan.resume.length + plan.create.length;
      const plural = (n) => (n === 1 ? "" : "s");
      return [
        `Enable ${count(total)} in ${where}?`,
        plan.resume.length ? `${plan.resume.length} disabled task${plural(plan.resume.length)} resume.` : "",
        plan.create.length
          ? `${plan.create.length} without a task get${plan.create.length === 1 ? "s" : ""} a new Windows task, started a minute apart, that fires while you are signed in.`
          : "",
      ]
        .filter(Boolean)
        .join(" ");
    }

    // Enable all and Disable all for a set of bindings. Each stays visible but
    // greyed out when it has nothing to change.
    function bulkButtons(bindings, where) {
      if (!state.scheduling || state.scheduleError) return null;
      const plan = switchPlan(bindings, taskFor);
      const turnOn = [...plan.resume, ...plan.create];
      const enable = actionButton("Enable all", () => switchBindings(turnOn, true), { confirm: enableQuestion(plan, where) });
      const disable = actionButton("Disable all", () => switchBindings(plan.disable, false), {
        confirm: `Disable ${count(plan.disable.length)} in ${where}? Their Windows tasks stay, with their intervals, but do not fire until you enable them.`,
      });
      enable.disabled = turnOn.length === 0;
      disable.disabled = plan.disable.length === 0;
      return el("div", { class: "bulk" }, enable, disable);
    }

    function switchText(bindings) {
      if (!state.scheduling || state.scheduleError) return count(bindings.length);
      return switchSummary(switchPlan(bindings, taskFor), bindings.length);
    }

    function scheduleCell(binding) {
      if (!state.scheduling) return el("span", { class: "muted small" }, "Scheduling needs Windows.");
      const task = taskFor(binding.name);
      if (!task) {
        return actionButton("Schedule it", async () => (await ctx.api.installSchedule(binding.name), loadBindings()), {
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
        actionButton(disabled ? "Enable" : "Disable", () => switchBindings([binding.name], disabled), disabled ? { tone: "primary" } : {}),
        actionButton("Unschedule", async () => (await ctx.api.removeSchedule(binding.name), loadBindings()), {
          confirm: `Delete the Windows task Archon-${binding.name}? The binding file stays.`,
        }),
      );
    }

    // One project's bindings under a header that folds them away and carries
    // its Enable all and Disable all.
    function groupPanel(group) {
      const open = state.open.has(group.key);
      const body = el("div", { class: "group-body", hidden: !open }, group.bindings.map(bindingCard));
      const toggle = el("button", { type: "button", class: "group-toggle", "aria-expanded": String(open) }, group.label);
      toggle.addEventListener("click", () => {
        const opening = body.hidden;
        body.hidden = !opening;
        toggle.setAttribute("aria-expanded", String(opening));
        if (opening) state.open.add(group.key);
        else state.open.delete(group.key);
      });
      return el(
        "div",
        { class: "panel binding-group" },
        el(
          "div",
          { class: "group-head" },
          toggle,
          el("span", { class: "muted small" }, switchText(group.bindings)),
          bulkButtons(group.bindings, group.label),
        ),
        group.cwd ? el("code", { class: "group-folder small" }, group.cwd) : null,
        body,
      );
    }

    function groupList() {
      const groups = groupBindings(state.bindings, state.projects);
      // A single project opens on the first load; after that, what the person opened stays open.
      if (!state.grouped && groups.length === 1) state.open.add(groups[0].key);
      state.grouped = true;
      const everything =
        groups.length > 1
          ? el(
              "div",
              { class: "group-head all-groups" },
              el("strong", {}, "All projects"),
              el("span", { class: "muted small" }, switchText(state.bindings)),
              bulkButtons(state.bindings, "all projects"),
            )
          : null;
      return [everything, groups.map(groupPanel)];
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
          const { rescheduled } = await ctx.api.updateBinding(binding.name, changes);
          state.saved = { name: binding.name, rescheduled };
          // A new folder moves the binding to another project; show it there.
          state.open.add(folderKey(changes.cwd));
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

    function facts(binding) {
      return el(
        "dl",
        { class: "facts" },
        el("dt", {}, "Runs in"),
        el("dd", {}, el("code", {}, binding.cwd ?? "")),
        el("dt", {}, "Resource"),
        el("dd", {}, `${binding.resource ?? ""} (capacity ${binding.capacity ?? "?"}, overlap ${binding.overlap ?? "?"})`),
        el("dt", {}, "Inputs"),
        el("dd", {}, el("pre", { class: "inline" }, inputsText(binding.inputs) || "none")),
        el("dt", {}, "File"),
        el("dd", {}, el("code", {}, binding.path)),
      );
    }

    function savedNotice(binding) {
      if (state.saved?.name !== binding.name) return null;
      const { rescheduled } = state.saved;
      state.saved = null;
      return notice(rescheduled ? `Saved. Its Windows task now fires ${formatInterval(binding.intervalSeconds)}.` : "Saved.");
    }

    function bindingCard(binding) {
      const output = el("div", {});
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
            },
            { confirm: `Fire ${binding.name} now? It starts ${binding.workflow} the same way its schedule would.` },
          ),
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
        const [listing, schedules] = await Promise.all([ctx.api.bindings(), ctx.api.schedules().catch((error) => ({ supported: true, error }))]);
        state.directory = listing.directory;
        state.bindings = listing.bindings ?? [];
        state.defaultHome = listing.defaultHome !== false;
        state.scheduling = schedules.supported !== false;
        state.scheduleError = schedules.error ?? null;
        state.tasks = new Map((schedules.tasks ?? []).map((t) => [t.name, t]));
        replace(
          bindingList,
          schedules.error ? notice(`Task Scheduler: ${schedules.error.message}`, "error") : null,
          state.defaultHome ? null : notice("ARCHON_HOME is not the default. Scheduled tasks run archon with the default home.", "error"),
          state.bindings.length ? groupList() : notice(`No bindings yet. They live in ${state.directory}.`),
        );
      } catch (error) {
        replace(bindingList, notice(error.message, "error"));
      }
    }

    // Archon 0.14's `trigger list` rows: { id, sourceInstanceId, deliveryId,
    // outcome, reason, receivedAt }. A row without an id still shows as raw JSON.
    function receiptRow(receipt) {
      const id = typeof receipt?.id === "string" ? receipt.id : null;
      const detail = el("div", {});
      return el(
        "li",
        {},
        el(
          "div",
          { class: "item-head" },
          el("code", {}, id ? id.slice(0, 8) : "receipt"),
          receipt?.outcome ? el("span", { class: "pill" }, receipt.outcome) : null,
          receipt?.sourceInstanceId ? el("span", {}, receipt.sourceInstanceId) : null,
          receipt?.receivedAt ? el("span", { class: "muted small" }, ago(receipt.receivedAt)) : null,
          id
            ? actionButton("Inspect", async () => {
                const shown = await ctx.api.receipt(id);
                replace(detail, el("pre", { class: "json" }, shown.text ?? JSON.stringify(shown.receipt, null, 2)));
              })
            : null,
        ),
        receipt?.reason ? el("p", { class: "muted small" }, receipt.reason) : null,
        id ? null : el("pre", { class: "inline" }, JSON.stringify(receipt)),
        detail,
      );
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

      // A queue binding names its own file in its inputs; keep that in step with the name.
      fields.name.addEventListener("input", () => {
        const key = SELF_INPUT[preset.value];
        if (!key) return;
        const lines = fields.inputs.value.split("\n").map((line) =>
          line.startsWith(`${key}=`) ? `${key}=${joinPath(state.directory, `${fields.name.value}.json`)}` : line,
        );
        fields.inputs.value = lines.join("\n");
      });
      project.addEventListener("change", apply);
      preset.addEventListener("change", apply);
      apply();

      const save = actionButton(
        "Save binding",
        async () => {
          if (!state.identity?.runAsUserId) throw new Error("archon trigger whoami did not give a user id.");
          const values = settings.read();
          await ctx.api.createBinding({ ...values, name: fields.name.value, runAsUserId: state.identity.runAsUserId });
          state.open.add(folderKey(values.cwd));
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
