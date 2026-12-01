// A trigger binding's fields on the Triggers page: the controls a new binding
// and an edit share, and the facts a binding's card shows.
import { el } from "./dom.js";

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

export function label(text, control, hint) {
  const note = hint ? el("span", { class: "muted small" }, hint) : null;
  return el("label", { class: "field" }, el("span", {}, text), control, note);
}

function fieldControls() {
  const option = (value) => el("option", { value }, value);
  const isolations = ["worktree", "default", "in-place"];
  return {
    workflow: el("input", { type: "text", required: true }),
    cwd: el("input", { type: "text", required: true }),
    resource: el("input", { type: "text", required: true }),
    hostId: el("input", { type: "text", value: "local" }),
    minutes: el("input", { type: "number", min: "1", value: "30" }),
    overlap: el("select", {}, option("skip"), option("queue")),
    capacity: el("input", { type: "number", min: "1", max: "32", value: "1" }),
    isolation: el("select", {}, isolations.map(option)),
    inputs: el("textarea", { rows: "5", spellcheck: "false" }),
  };
}

function minutesOf(seconds) {
  return Number.isFinite(seconds) ? String(seconds / 60) : "30";
}

const HINTS = {
  cwd: "The folder the workflow starts in.",
  resource: "Runs that share a resource share its capacity.",
  overlap:
    "skip drops a start while the resource is full; queue waits for a slot.",
  capacity:
    "How many runs on this resource may run at once. Archon fixes it the " +
    "first time the resource runs.",
  isolation:
    "worktree gives each run its own checkout; default uses the project's " +
    "setting.",
  hostId: "Names this machine to archon trigger drain.",
  inputs: "One name=value per line.",
};

// The controls a new binding and an edit share. fill() sets them from a
// binding's values; read() gives the request body without the name and user.
export function settingFields() {
  const fields = fieldControls();
  return {
    fields,
    fill: (values) => {
      fields.workflow.value = values.workflow ?? "";
      fields.cwd.value = values.cwd ?? "";
      fields.resource.value = values.resource ?? "";
      fields.hostId.value = values.hostId ?? "local";
      fields.minutes.value = minutesOf(values.intervalSeconds);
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
      label("Runs in", fields.cwd, HINTS.cwd),
      label("Resource", fields.resource, HINTS.resource),
      label("Every (minutes)", fields.minutes),
      label("Overlap", fields.overlap, HINTS.overlap),
      label("Capacity", fields.capacity, HINTS.capacity),
      label("Isolation", fields.isolation, HINTS.isolation),
      label("Host id", fields.hostId, HINTS.hostId),
      label("Inputs", fields.inputs, HINTS.inputs),
    ],
  };
}

// What a binding's card shows when it is not being edited.
export function facts(binding) {
  const capacity = binding.capacity ?? "?";
  const overlap = binding.overlap ?? "?";
  const inputs = inputsText(binding.inputs) || "none";
  return el(
    "dl",
    { class: "facts" },
    el("dt", {}, "Runs in"),
    el("dd", {}, el("code", {}, binding.cwd ?? "")),
    el("dt", {}, "Resource"),
    el(
      "dd",
      {},
      `${binding.resource ?? ""} (capacity ${capacity}, overlap ${overlap})`,
    ),
    el("dt", {}, "Inputs"),
    el("dd", {}, el("pre", { class: "inline" }, inputs)),
    el("dt", {}, "File"),
    el("dd", {}, el("code", {}, binding.path)),
  );
}
