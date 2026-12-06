// Pure decisions the Triggers page's binding form makes: its interval, the
// project a folder belongs to, the resources it can share and the inputs a
// workflow declares. No DOM here, so node --test covers every rule
// (tests/console-binding-model.test.mjs). Presets live in trigger-model.js.

// The binding form's interval, in hours when it is whole hours.
export function intervalParts(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return { amount: 30, unit: "minutes" };
  return seconds % 3600 === 0 ? { amount: seconds / 3600, unit: "hours" } : { amount: seconds / 60, unit: "minutes" };
}

export function intervalSeconds({ amount, unit }) {
  return Math.round(Number(amount) * (unit === "hours" ? 3600 : 60));
}

// Windows folder names ignore case, and a trailing separator changes nothing.
const folderKey = (path) =>
  typeof path === "string" && path.trim() ? path.trim().replaceAll("/", "\\").replace(/\\+$/, "").toLowerCase() : "";

// The registered project whose folder a binding runs in, or null.
export function projectForFolder(projects, cwd) {
  const key = folderKey(cwd);
  if (!key) return null;
  return (projects ?? []).find((project) => folderKey(project?.default_cwd) === key) ?? null;
}

// The resources a binding can claim: the suggested one, the one it has, then
// every resource another binding claims. Bindings on one resource share its
// capacity, so each choice says who else is on it and, when they agree, at
// what capacity.
export function resourceChoices(bindings, { self, suggested, current }) {
  const users = new Map();
  for (const binding of bindings ?? []) {
    if (!binding?.resource || binding.name === self) continue;
    if (!users.has(binding.resource)) users.set(binding.resource, []);
    users.get(binding.resource).push(binding);
  }
  const choices = [];
  const add = (value) => {
    if (!value || choices.some((choice) => choice.value === value)) return;
    const sharing = users.get(value) ?? [];
    const capacities = new Set(sharing.map((b) => b.capacity).filter(Number.isInteger));
    choices.push({
      value,
      sharedWith: sharing.map((b) => b.name),
      capacity: capacities.size === 1 ? [...capacities][0] : null,
    });
  };
  add(suggested);
  add(current);
  [...users.keys()].sort().forEach(add);
  return choices;
}

// Saved bindings on `resource` at a different capacity, the edited binding's
// own saved file included. Archon fixes a resource's capacity the first time
// a binding claims it and rejects every later fire that declares another
// (resource_capacity_conflict), so raising a binding's capacity on the
// resource it already used stops it from ever starting.
export function capacityConflicts(bindings, { resource, capacity }) {
  return (bindings ?? [])
    .filter((b) => b?.resource === resource && Number.isInteger(b.capacity) && b.capacity !== capacity)
    .map((b) => ({ name: b.name, capacity: b.capacity }));
}

// An input row's value that stands for this binding's own file, whatever the
// binding ends up named.
export const SELF_BINDING = "@self";

// The rows of a binding's inputs. Each input the workflow declares is a row,
// and one named *_binding names a binding file, so it picks from the bindings.
// An input the file has that the workflow does not declare stays as an extra
// row, so an edit never drops it. With no declaration to go by (declared is
// null), every input the file has is a plain row.
export function inputRows(declared, current, selfPath) {
  const rest = { ...(current ?? {}) };
  const rows = (declared ?? []).map((input) => {
    const value = String(rest[input.name] ?? "");
    delete rest[input.name];
    const names = input.name.endsWith("_binding");
    return {
      ...input,
      kind: names ? "binding" : "text",
      extra: false,
      value: names && selfPath && value === selfPath ? SELF_BINDING : value,
    };
  });
  for (const [name, value] of Object.entries(rest)) {
    rows.push({
      name,
      required: false,
      default: null,
      description: "",
      kind: "text",
      extra: declared !== null,
      value: String(value ?? ""),
    });
  }
  return rows;
}

// The choices for an input that names a binding file: none (when optional),
// this binding, the others, and the value it has even if no binding has that path.
export function bindingInputOptions(bindings, { self, required, value }) {
  const options = required ? [] : [{ value: "", label: "None" }];
  options.push({ value: SELF_BINDING, label: "This binding" });
  for (const binding of bindings ?? []) {
    if (binding?.name === self || !binding?.path) continue;
    options.push({
      value: binding.path,
      label: binding.workflow ? `${binding.name} (${binding.workflow})` : binding.name,
    });
  }
  if (value && !options.some((option) => option.value === value))
    options.push({ value, label: `${value} (no such binding)` });
  return options;
}

// The inputs a binding saves: filled rows only, so an empty optional input
// takes the workflow's default, and SELF_BINDING becomes the binding's file.
export function bindingInputs(rows, selfPath) {
  const inputs = {};
  for (const row of rows) {
    const value = row.value === SELF_BINDING ? selfPath : String(row.value ?? "").trim();
    if (value) inputs[row.name] = value;
  }
  return inputs;
}
