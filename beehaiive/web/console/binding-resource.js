// The resource a binding claims, and its capacity. The resource is one another
// binding already claims or a new one. The notes say who shares it, and warn
// when the capacity differs from theirs.
import { el, replace } from "./dom.js";
import { label, options } from "./binding-controls.js";
import { capacityConflicts, resourceChoices } from "./binding-model.js";

const OTHER_RESOURCE = "@resource";
const ALONE =
  "Only this binding claims it, so its capacity limits its own runs.";
const CAPACITY_HINT =
  "How many runs on this resource may go at once. Archon fixes it the " +
  "first time a binding fires on the resource.";

// self is the binding's name (null while it has none). suggestion() is the
// resource its workflow and project suggest.
export function resourcePicker(bindings, { self, suggestion }) {
  const fields = resourceFields();
  const notes = resourceNotes(bindings, self);
  const customField = label("New resource", fields.customResource);
  let picked = false;

  const custom = () => fields.resource.value === OTHER_RESOURCE;
  const value = () =>
    custom() ? fields.customResource.value.trim() : fields.resource.value;
  const renderNotes = () => {
    customField.hidden = !custom();
    notes.render(value(), Number(fields.capacity.value));
  };
  const render = (current) => {
    const suggested = suggestion();
    const choices = resourceChoices(bindings, { self, suggested, current });
    replace(fields.resource, choiceOptions(choices, current));
    if (!choices.length) fields.resource.value = OTHER_RESOURCE;
    renderNotes();
  };
  // A saved binding's resource counts as picked, so a change of workflow
  // does not replace it.
  const fill = ({ resource, capacity }, wasPicked) => {
    picked = wasPicked;
    fields.capacity.value = String(capacity ?? 1);
    render(resource || suggestion());
  };
  // Follow the suggestion until the person picks a resource.
  const suggest = () => {
    if (!picked) render(suggestion());
  };

  fields.resource.addEventListener("change", () => {
    picked = true;
    renderNotes();
  });
  fields.customResource.addEventListener("input", renderNotes);
  fields.capacity.addEventListener("input", renderNotes);
  const labels = () => [
    label("Resource", fields.resource, notes.resource),
    customField,
    label("Capacity", fields.capacity, notes.capacity),
  ];
  return { fields, value, fill, suggest, labels };
}

const resourceFields = () => ({
  resource: el("select", {}),
  customResource: el("input", {
    type: "text",
    placeholder: "kind:owner/repo:queue",
  }),
  capacity: el("input", { type: "number", min: "1", max: "32", value: "1" }),
});

// The claimed resources, each naming who else claims it, then a new one.
const choiceOptions = (choices, current) => [
  ...options(choices.map(choiceOption), current),
  el("option", { value: OTHER_RESOURCE }, "A new resource..."),
];

function choiceOption({ value, sharedWith }) {
  if (!sharedWith.length) return { value, label: value };
  return { value, label: `${value}  (shared with ${sharedWith.join(", ")})` };
}

// The notes under the resource and the capacity.
function resourceNotes(bindings, self) {
  const resource = el("span", { class: "muted small" });
  const capacity = el("span", { class: "small" });
  const render = (claimed, wanted) => {
    replace(resource, sharingNote(bindings, self, claimed));
    const asked = { resource: claimed, capacity: wanted };
    const conflicts = capacityConflicts(bindings, asked);
    capacity.className = conflicts.length ? "small warn" : "small muted";
    replace(capacity, conflictNote(conflicts, self) ?? CAPACITY_HINT);
  };
  return { resource, capacity, render };
}

function sharingNote(bindings, self, resource) {
  const claims = { self, suggested: "", current: "" };
  const chosen = resourceChoices(bindings, claims).find(
    (choice) => choice.value === resource,
  );
  if (!chosen) return ALONE;
  const names = chosen.sharedWith.join(", ");
  return `Shared with ${names}: their runs count against one capacity.`;
}

// Archon refuses a fire whose capacity differs from the resource's first one.
function conflictNote(conflicts, self) {
  if (!conflicts.length) return null;
  const who = (c) =>
    c.name === self
      ? `this binding was saved with ${c.capacity}`
      : `${c.name} has ${c.capacity}`;
  return (
    `On this resource ${conflicts.map(who).join(", ")}. Archon fixes a ` +
    "resource's capacity the first time a binding fires on it and rejects " +
    `every fire that declares another. Keep ${conflicts[0].capacity}, or ` +
    "pick a new resource for a new capacity."
  );
}
