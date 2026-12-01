// A binding's card on the Triggers page: its facts, how its newest fire went,
// its Windows task, the buttons that act on it, and the edit form that takes
// the facts' place.
import { actionButton, ago, el, notice, replace } from "../dom.js";
import { bindingFields } from "../binding-fields.js";
import { fireSummary, formatInterval } from "../binding-model.js";

const PAUSED_TITLE = "Triggers are paused for a restart. Resume them first.";
const pausedButton = (text) => el("button", { type: "button", disabled: true, title: PAUSED_TITLE }, text);

function inputsText(inputs) {
  return Object.entries(inputs ?? {})
    .map(([k, v]) => `${k}=${v}`)
    .join("\n");
}

// What a binding's card shows when it is not being edited.
function facts(binding) {
  const capacity = binding.capacity ?? "?";
  const overlap = binding.overlap ?? "?";
  const inputs = inputsText(binding.inputs) || "none";
  return el(
    "dl",
    { class: "facts" },
    el("dt", {}, "Runs in"),
    el("dd", {}, el("code", {}, binding.cwd ?? "")),
    el("dt", {}, "Resource"),
    el("dd", {}, `${binding.resource ?? ""} (capacity ${capacity}, overlap ${overlap})`),
    el("dt", {}, "Inputs"),
    el("dd", {}, el("pre", { class: "inline" }, inputs)),
    el("dt", {}, "File"),
    el("dd", {}, el("code", {}, binding.path)),
  );
}

// How a binding's newest fire went, or nothing when no receipt says.
export function fireNotice(health) {
  const summary = fireSummary(health);
  if (!summary) return null;
  const when = health.receivedAt ? [" ", ago(health.receivedAt)] : null;
  const lead = summary.lead ? [summary.lead, when, ": "] : null;
  const tone = `notice ${summary.tone}`;
  return el("p", { class: tone }, lead, summary.detail);
}

// The card maker for one page. view is what the page shares with its cards:
//   state: the page's { scheduling, saved, fireSlots }
//   paused(): whether enabling, scheduling and firing wait for Resume
//   taskFor(name): the binding's Windows task, or null
//   switchTo(names, enabled), reload(), fired() after a fire, reveal(cwd)
export function bindingCards(ctx, page, view) {
  const { state, paused, taskFor, switchTo, reload } = view;

  function switchButton(binding, task) {
    if (task.held) {
      return actionButton("Keep off", () => switchTo([binding.name], false), {
        confirm: `Keep ${binding.name} off when the triggers resume? Its Windows task stays, disabled, until you enable it.`,
      });
    }
    if (task.state !== "Disabled") return actionButton("Disable", () => switchTo([binding.name], false));
    if (paused()) return pausedButton("Enable");
    return actionButton("Enable", () => switchTo([binding.name], true), { tone: "primary" });
  }

  function scheduleCell(binding) {
    if (!state.scheduling) return el("span", { class: "muted small" }, "Scheduling needs Windows.");
    const task = taskFor(binding.name);
    if (!task) {
      if (paused()) return el("span", { class: "muted small" }, "Resume the triggers to schedule it.");
      return actionButton("Schedule it", async () => (await ctx.api.installSchedule(binding.name), reload()), {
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
      actionButton("Unschedule", async () => (await ctx.api.removeSchedule(binding.name), reload()), {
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
        const { rescheduled, warning } = await ctx.api.updateBinding(binding.name, changes);
        state.saved = { name: binding.name, rescheduled, warning };
        // A new folder moves the binding to another project; show it there.
        view.reveal(changes.cwd);
        await reload();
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

  function fireButton(binding, output) {
    if (paused()) return pausedButton("Fire now");
    return actionButton(
      "Fire now",
      async () => {
        replace(output, notice("Firing..."));
        const result = await ctx.api.fire(binding.name);
        replace(output, el("pre", { class: `inline ${result.ok ? "" : "error"}` }, result.output || (result.ok ? "Fired." : `Exit ${result.code}`)));
        view.fired();
      },
      { confirm: `Fire ${binding.name} now? It starts ${binding.workflow} the same way its schedule would.` },
    );
  }

  function editButton(binding, body) {
    const edit = el("button", { type: "button" }, "Edit");
    edit.addEventListener("click", () => {
      edit.hidden = true;
      const close = () => ((edit.hidden = false), replace(body, facts(binding)));
      replace(body, editForm(binding, close));
    });
    return edit;
  }

  return function bindingCard(binding) {
    const output = el("div", {});
    const fired = el("div", {});
    state.fireSlots.set(binding.name, fired);
    const body = el("div", {}, binding.error ? notice(binding.error, "error") : facts(binding));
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
        binding.error ? null : editButton(binding, body),
        fireButton(binding, output),
        scheduleCell(binding),
        actionButton("Delete", async () => (await ctx.api.deleteBinding(binding.name), reload()), {
          confirm: `Delete the binding ${binding.name}? Its file goes, and so does its Windows task if it has one. Archon keeps the history of past fires.`,
          tone: "danger",
        }),
      ),
      output,
    );
  };
}
