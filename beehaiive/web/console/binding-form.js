// The Triggers page's New binding form. A preset fills it for one project,
// and the person can change every field before saving.
import { label, settingFields } from "./binding-fields.js";
import { revealGroup } from "./binding-groups-panel.js";
import { actionButton, el, replace } from "./dom.js";
import { BINDING_PRESETS, joinPath, presetBinding } from "./trigger-model.js";

const SELF_INPUT = {
  "build-queue": "build_queue_binding",
  "merge-queue": "merge_queue_binding",
};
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
const PRESET_HINT =
  "Fills the fields with that workflow's usual settings. Change anything" +
  " before saving.";
const NEEDS =
  "The PBI queues need gh signed in with push access, and quality-guard" +
  " installed for build and merge. The SDLC pack's queues need its forge" +
  " check to pass, a maintainers.json on the default branch and CI. Run each" +
  " queue once by hand before you schedule it.";

// The inputs text with each `key=` line set to `value`. A queue binding
// names its own file in its inputs, so that line follows the binding's name.
function withInput(text, key, value) {
  const set = (line) => (line.startsWith(`${key}=`) ? `${key}=${value}` : line);
  return text.split("\n").map(set).join("\n");
}

function projectSelect(page) {
  const chosen = page.params.project;
  const option = (p) =>
    el("option", { value: p.id, selected: p.id === chosen }, p.name);
  const options = page.state.projects.map(option);
  return el("select", { "aria-label": "Project" }, options);
}

function presetSelect() {
  const option = (key) => el("option", { value: key }, PRESET_LABELS[key]);
  return el(
    "select",
    { "aria-label": "Preset" },
    Object.keys(BINDING_PRESETS).map(option),
    el("option", { value: "" }, "Custom"),
  );
}

function newForm(page) {
  const settings = settingFields();
  const name = el("input", { type: "text", required: true });
  return {
    project: projectSelect(page),
    preset: presetSelect(),
    settings,
    fields: { ...settings.fields, name },
  };
}

// Fills the fields from the chosen preset for the chosen project.
function apply(page, form) {
  const { state } = page;
  const chosen = state.projects.find((p) => p.id === form.project.value);
  if (!form.preset.value || !chosen) return;
  const hostId = form.fields.hostId.value || "local";
  const where = { project: chosen, directory: state.directory, hostId };
  const filled = presetBinding(form.preset.value, where);
  form.fields.name.value = filled.name;
  form.settings.fill(filled);
}

function followName(page, form) {
  const { fields } = form;
  const key = SELF_INPUT[form.preset.value];
  if (!key) return;
  const file = joinPath(page.state.directory, `${fields.name.value}.json`);
  fields.inputs.value = withInput(fields.inputs.value, key, file);
}

async function saveBinding(page, form) {
  const { state } = page;
  const user = state.identity?.runAsUserId;
  if (!user) throw new Error("archon trigger whoami did not give a user id.");
  const name = form.fields.name.value;
  const made = { ...form.settings.read(), name, runAsUserId: user };
  const { binding, warning } = await page.api.createBinding(made);
  state.saved = { name: binding.name, rescheduled: false, warning };
  revealGroup(page.groups, form.fields.cwd.value);
  await page.reload();
}

function runsAs(identity) {
  const cli = identity?.cliIdentity ? ` (${identity.cliIdentity})` : "";
  const user = el("code", {}, identity?.runAsUserId ?? "unknown");
  return el("p", { class: "muted small" }, "Runs as ", user, cli);
}

export function renderForm(page) {
  const form = newForm(page);
  const { fields } = form;
  fields.name.addEventListener("input", () => followName(page, form));
  form.project.addEventListener("change", () => apply(page, form));
  form.preset.addEventListener("change", () => apply(page, form));
  apply(page, form);
  const save = () => saveBinding(page, form);
  const saveButton = actionButton("Save binding", save, { tone: "primary" });
  replace(
    page.slots.formSlot,
    el(
      "div",
      { class: "binding-form" },
      label("Project", form.project),
      label("Preset", form.preset, PRESET_HINT),
      label("Name", fields.name, "The file name and the binding id."),
      form.settings.labels(),
      runsAs(page.state.identity),
      el("p", { class: "muted small" }, NEEDS),
      el("div", { class: "row" }, saveButton),
    ),
  );
}
