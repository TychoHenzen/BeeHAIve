// The Triggers page's New binding form. A preset fills every field for the
// chosen project; Custom leaves them for the person, who can change every
// field before saving.
import { label } from "./binding-controls.js";
import { bindingFields } from "./binding-fields.js";
import { revealGroup } from "./binding-groups-panel.js";
import { actionButton, el, replace } from "./dom.js";
import { BINDING_PRESETS, joinPath, presetBinding } from "./trigger-model.js";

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

function presetSelect() {
  const option = (key) => el("option", { value: key }, PRESET_LABELS[key]);
  return el(
    "select",
    { "aria-label": "Preset" },
    Object.keys(BINDING_PRESETS).map(option),
    el("option", { value: "" }, "Custom"),
  );
}

// The file the binding will be once it has a name. An input that names this
// binding's own file follows it.
function selfPathOf(page, name) {
  return () => {
    const file = name.value.trim();
    return file ? joinPath(page.state.directory, `${file}.json`) : "";
  };
}

function newForm(page) {
  const name = el("input", { type: "text", required: true });
  const form = { preset: presetSelect(), name, settings: null };
  form.settings = bindingFields(page.fieldChoices(), {
    self: null,
    selfPath: selfPathOf(page, name),
    onProject: (project) => apply(page, form, project),
  });
  return form;
}

// Fills the fields from the chosen preset for the project. False when there
// is no preset or no project, so the fields stay as they are.
function apply(page, form, project) {
  if (!form.preset.value || !project) return false;
  const hostId = form.settings.fields.hostId.value.trim() || "local";
  const where = { project, directory: page.state.directory, hostId };
  const filled = presetBinding(form.preset.value, where);
  form.name.value = filled.name;
  form.settings.fill(filled, { picked: false });
  return true;
}

// The project the page was opened for, else the first one.
function firstProject(page) {
  const { projects } = page.state;
  const asked = projects.find((p) => p.id === page.params.project);
  return asked ?? projects[0] ?? null;
}

async function saveBinding(page, form) {
  const { state } = page;
  const user = state.identity?.runAsUserId;
  if (!user) throw new Error("archon trigger whoami did not give a user id.");
  const body = form.settings.read();
  const name = form.name.value.trim();
  const made = { ...body, name, runAsUserId: user };
  const { binding, warning } = await page.api.createBinding(made);
  state.saved = { name: binding.name, rescheduled: false, warning };
  revealGroup(page.groups, body.cwd);
  await page.reload();
  // A fresh form, whose choices know the binding just saved.
  renderForm(page);
}

function runsAs(identity) {
  const cli = identity?.cliIdentity ? ` (${identity.cliIdentity})` : "";
  const user = el("code", {}, identity?.runAsUserId ?? "unknown");
  return el("p", { class: "muted small" }, "Runs as ", user, cli);
}

export function renderForm(page) {
  const form = newForm(page);
  form.name.addEventListener("input", () => form.settings.renamed());
  form.preset.addEventListener("change", () =>
    apply(page, form, form.settings.project()),
  );
  const first = firstProject(page);
  if (!apply(page, form, first)) {
    const blank = { cwd: first?.default_cwd ?? "", hostId: "local" };
    form.settings.fill(blank, { picked: false });
  }
  const save = () => saveBinding(page, form);
  const saveButton = actionButton("Save binding", save, { tone: "primary" });
  replace(
    page.slots.formSlot,
    el(
      "div",
      { class: "binding-form" },
      label("Preset", form.preset, PRESET_HINT),
      label("Name", form.name, "The file name and the binding id."),
      form.settings.labels(),
      runsAs(page.state.identity),
      el("p", { class: "muted small" }, NEEDS),
      el("div", { class: "row" }, saveButton),
    ),
  );
}
