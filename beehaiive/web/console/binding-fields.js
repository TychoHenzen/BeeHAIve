// A trigger binding's fields on the Triggers page: the controls a new binding
// and an edit share. The controls are choices wherever Archon or the other
// bindings already know the answer. The project sets the folder, the folder
// lists its workflows, the workflow declares its inputs, and the resource is a
// new one or one another binding already claims. Free text is left only for a
// folder no project has and a resource no binding has.
import { label } from "./binding-controls.js";
import { folderPicker } from "./binding-folder.js";
import { inputsFieldset } from "./binding-inputs.js";
import { resourcePicker } from "./binding-resource.js";
import {
  fillRunSettings,
  intervalLabel,
  intervalOf,
  runLabels,
  runSettings,
} from "./binding-settings.js";
import { workflowPicker } from "./binding-workflow.js";
import { suggestedResource } from "./trigger-model.js";

const PROJECT_HINT = "The binding's runs start in this project's folder.";

// page: { projects, bindings, workflowsFor }. self is the binding's name (null
// while it has none), selfPath() its file ("" while it has no name).
// onProject(project) runs when the person picks a project; when it returns
// true it has refilled the fields itself.
export function bindingFields(page, { self, selfPath, onProject = null }) {
  const parts = {
    cwd: "",
    inputs: inputsFieldset(page.bindings, { self, selfPath }),
    folders: folderPicker(page.projects),
    settings: runSettings(page.bindings),
  };
  parts.workflow = workflowPicker(page.workflowsFor, () =>
    workflowPicked(parts),
  );
  parts.resource = resourcePicker(page.bindings, {
    self,
    suggestion: () => suggestion(parts),
  });
  listen(parts, onProject);
  return {
    fields: fieldsOf(parts),
    project: parts.folders.chosen,
    // Set every field from a binding or a preset. A saved binding's resource
    // counts as picked, so a change of workflow does not replace it.
    fill: (values, { picked = true } = {}) => fill(parts, values, picked),
    // The request body without the name and run-as user.
    read: () => read(parts),
    // The binding's own file moved (a new name), so rows that point at it
    // say so.
    renamed: () => parts.inputs.render(),
    labels: () => labels(parts),
  };
}

const fieldsOf = ({ folders, workflow, resource, settings }) => ({
  project: folders.project,
  folder: folders.folder,
  workflow: workflow.select,
  amount: settings.amount,
  unit: settings.unit,
  ...resource.fields,
  overlap: settings.overlap,
  isolation: settings.isolation,
  hostId: settings.hostId,
});

const suggestion = ({ workflow, folders, settings }) =>
  suggestedResource(
    workflow.name(),
    folders.chosen(),
    settings.hostId.value.trim() || "local",
  );

function listen(parts, onProject) {
  const { folders } = parts;
  folders.project.addEventListener("change", () => {
    folders.showFolderField();
    const chosen = folders.chosen();
    if (chosen && onProject?.(chosen)) return;
    moveTo(parts, folders.cwd());
  });
  folders.folder.addEventListener("change", () =>
    moveTo(parts, folders.folder.value.trim()),
  );
  parts.settings.hostId.addEventListener("change", () =>
    parts.resource.suggest(),
  );
}

function moveTo(parts, cwd) {
  parts.cwd = cwd;
  loadWorkflows(parts, parts.inputs.values());
}

// Another workflow declares other inputs and suggests another resource.
function workflowPicked(parts) {
  rebuildRows(parts, parts.inputs.values());
  parts.resource.suggest();
}

// The rows for the current workflow, keeping whatever was already filled in.
function rebuildRows({ inputs, workflow }, values) {
  const shown = {
    workflow: workflow.name(),
    declared: workflow.declared(),
    listed: workflow.listed(),
  };
  inputs.rebuild(shown, values);
}

async function loadWorkflows(parts, values) {
  const listing = parts.workflow.load(parts.cwd);
  rebuildRows(parts, values);
  if (!(await listing)) return;
  rebuildRows(parts, values);
  parts.resource.suggest();
}

function fill(parts, values, picked) {
  const { folders } = parts;
  folders.show(values.cwd);
  parts.cwd = values.cwd || folders.chosen()?.default_cwd || "";
  parts.workflow.set(values.workflow ?? "");
  fillRunSettings(parts.settings, values);
  parts.resource.fill(values, picked);
  return loadWorkflows(parts, values.inputs ?? {});
}

function read(parts) {
  const { workflow, settings, resource } = parts;
  checkFilled(parts);
  return {
    workflow: workflow.name(),
    cwd: parts.cwd,
    resource: resource.value(),
    hostId: settings.hostId.value.trim(),
    intervalSeconds: intervalOf(settings),
    overlap: settings.overlap.value,
    capacity: Number(resource.fields.capacity.value),
    isolation: settings.isolation.value,
    inputs: parts.inputs.values(),
  };
}

// Throws what the person still has to pick or fill in.
function checkFilled({ cwd, workflow, inputs, resource }) {
  if (!cwd) throw new Error("Pick a project or a folder.");
  if (!workflow.name()) throw new Error("Pick a workflow.");
  const missing = inputs.missing();
  if (missing.length) throw new Error(`Fill in: ${missing.join(", ")}`);
  if (!resource.value()) throw new Error("Name the new resource.");
}

const labels = ({ folders, workflow, settings, resource, inputs }) => [
  label("Project", folders.project, PROJECT_HINT),
  folders.field,
  label("Workflow", workflow.select, workflow.note),
  intervalLabel(settings),
  ...resource.labels(),
  ...runLabels(settings),
  inputs.slot,
];
