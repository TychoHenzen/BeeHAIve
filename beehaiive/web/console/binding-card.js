// One binding's card on the Triggers page: its facts, or the form that edits
// them, how its newest fire went, what its last stop did, and its buttons.
import { bindingFields } from "./binding-fields.js";
import { revealGroup } from "./binding-groups-panel.js";
import { pausedButton, scheduleCell } from "./binding-schedule.js";
import { actionButton, el, notice, replace } from "./dom.js";
import { formatInterval } from "./trigger-model.js";
import { loadHealth, loadReceipts } from "./trigger-receipts.js";
import { cardReport, deleteBinding } from "./trigger-stops.js";

const KEPT =
  "The name, binding id and run-as user stay. The next fire reads the saved" +
  " file. A new interval or folder also reinstalls its Windows task.";

const deleteQuestion = (name) =>
  `Delete the binding ${name}? Its Windows task goes, the starts Archon` +
  " still has queued for it are withdrawn, and then its file goes. Runs it" +
  " already started keep going. Archon keeps the history of past fires.";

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
  const resource = binding.resource ?? "";
  return el(
    "dl",
    { class: "facts" },
    el("dt", {}, "Runs in"),
    el("dd", {}, el("code", {}, binding.cwd ?? "")),
    el("dt", {}, "Resource"),
    el("dd", {}, `${resource} (capacity ${capacity}, overlap ${overlap})`),
    el("dt", {}, "Inputs"),
    el("dd", {}, el("pre", { class: "inline" }, inputs)),
    el("dt", {}, "File"),
    el("dd", {}, el("code", {}, binding.path)),
  );
}

// The card's facts, or in their place the same fields the New binding form
// has, filled from the file. Saving keeps the name, ids and run-as user.
function editForm(page, binding, close) {
  const selfPath = () => binding.path;
  const own = { self: binding.name, selfPath };
  const settings = bindingFields(page.fieldChoices(), own);
  settings.fill(binding);
  const save = async () => {
    const changes = settings.read();
    const updated = page.api.updateBinding(binding.name, changes);
    const { rescheduled, warning } = await updated;
    page.state.saved = { name: binding.name, rescheduled, warning };
    // A new folder moves the binding to another project; show it there.
    revealGroup(page.groups, changes.cwd);
    await page.reload();
  };
  const saveButton = actionButton("Save changes", save, { tone: "primary" });
  const cancel = el("button", { type: "button", onclick: close }, "Cancel");
  return el(
    "div",
    { class: "binding-form" },
    settings.labels(),
    el("p", { class: "muted small" }, KEPT),
    el("div", { class: "row" }, saveButton, cancel),
  );
}

// A save Archon may still refuse comes with a warning, shown until the next
// reload.
function savedNotice(page, binding) {
  const { state } = page;
  if (state.saved?.name !== binding.name) return null;
  const { rescheduled, warning } = state.saved;
  state.saved = null;
  const every = formatInterval(binding.intervalSeconds);
  const saved = rescheduled
    ? `Saved. Its Windows task now fires ${every}.`
    : "Saved.";
  return [notice(saved), warning ? notice(warning, "error") : null];
}

function editButton(page, binding, body) {
  if (binding.error) return null;
  const button = el("button", { type: "button" }, "Edit");
  const close = () => {
    button.hidden = false;
    replace(body, facts(binding));
  };
  button.addEventListener("click", () => {
    button.hidden = true;
    replace(body, editForm(page, binding, close));
  });
  return button;
}

function fireOutput(result) {
  const text = result.output || (result.ok ? "Fired." : `Exit ${result.code}`);
  return el("pre", { class: `inline ${result.ok ? "" : "error"}` }, text);
}

function fireButton(page, binding, output) {
  if (page.paused()) return pausedButton("Fire now");
  const fire = async () => {
    replace(output, notice("Firing..."));
    replace(output, fireOutput(await page.api.fire(binding.name)));
    loadReceipts(page);
    loadHealth(page);
  };
  const confirm =
    `Fire ${binding.name} now? It starts ${binding.workflow} the same way` +
    " its schedule would.";
  return actionButton("Fire now", fire, { confirm });
}

function deleteButton(page, binding) {
  const remove = () => deleteBinding(page, binding.name);
  const confirm = deleteQuestion(binding.name);
  return actionButton("Delete", remove, { confirm, tone: "danger" });
}

function cardHead(binding) {
  const every = formatInterval(binding.intervalSeconds);
  return el(
    "header",
    { class: "item-head" },
    el("strong", {}, binding.name),
    binding.workflow ? el("code", {}, binding.workflow) : null,
    el("span", { class: "muted small" }, every),
  );
}

function cardBody(binding) {
  if (binding.error) return el("div", {}, notice(binding.error, "error"));
  return el("div", {}, facts(binding));
}

export function bindingCard(page, binding) {
  const output = el("div", {});
  const fired = el("div", {});
  page.state.fireSlots.set(binding.name, fired);
  const body = cardBody(binding);
  return el(
    "article",
    { class: "panel binding" },
    cardHead(binding),
    savedNotice(page, binding),
    cardReport(page, binding),
    fired,
    body,
    el(
      "div",
      { class: "row" },
      editButton(page, binding, body),
      fireButton(page, binding, output),
      scheduleCell(page, binding),
      deleteButton(page, binding),
    ),
    output,
  );
}
