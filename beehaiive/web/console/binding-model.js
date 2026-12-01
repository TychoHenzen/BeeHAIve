// Pure decisions the Triggers page makes about binding files: presets,
// intervals, folders, resources and inputs. No DOM here, so node --test
// covers every rule (tests/binding-model.test.mjs).

// "https://github.com/owner/name.git" -> { host: "github.com", path: "owner/name" }
export function repoFromUrl(url) {
  if (typeof url !== "string") return null;
  const match = url.match(/^(?:https?:\/\/|git@)([^/:]+)[/:]([^/]+\/[^/]+?)(?:\.git)?\/?$/);
  return match ? { host: match[1], path: match[2] } : null;
}

export function joinPath(directory, file) {
  const sep = directory.includes("\\") ? "\\" : "/";
  return directory.endsWith(sep) ? `${directory}${file}` : `${directory}${sep}${file}`;
}

// Each preset fills the binding form; the person can change every field before
// saving. The pbi queues come from dod-guard's Archon workflows (their README,
// "Timer bindings"): one resource per queue, capacity 1, so a queue never runs
// beside itself while the others run side by side. They take no inputs. The
// discovery queue only decides what the other three found, so it runs every
// 4 h, like the SDLC pack's discoveries. The upkeep queue files Dependabot
// alerts, which change slowly, so it runs once a day.
const pbiQueue = (queue, intervalSeconds = 1800) => ({
  workflow: `pbi-${queue}-queue`,
  intervalSeconds,
  overlap: "skip",
  capacity: 1,
  isolation: "worktree",
  resource: (repo) => `pbi:${repo.host}/${repo.path}:${queue}`,
  inputs: () => ({}),
});

// dod-guard's two machine-wide workflows: one resource per host, since each
// covers every project on this machine whichever checkout it starts in. The
// pack's worktree-cleanup replaces the SDLC pack's archon-worktree-cleanup,
// which fails on submodules and long paths. The daily review reads a day of
// runs, so it runs once a day.
const perHost = (workflow, intervalSeconds, inputs) => ({
  workflow,
  perHost: true,
  intervalSeconds,
  overlap: "skip",
  capacity: 1,
  isolation: "default",
  resource: (_repo, hostId) => `${workflow}:${hostId}`,
  inputs: () => inputs,
});

// The rest are the SDLC pack's schedules, from its README.
export const BINDING_PRESETS = {
  "pbi-refine-queue": pbiQueue("refine"),
  "pbi-build-queue": pbiQueue("build"),
  "pbi-merge-queue": pbiQueue("merge"),
  "pbi-discovery-queue": pbiQueue("discovery", 14400),
  "pbi-upkeep-queue": pbiQueue("upkeep", 86400),
  "worktree-cleanup": perHost("worktree-cleanup", 21600, { include_closed: "false" }),
  "daily-review": perHost("daily-review", 86400, {}),
  "build-queue": {
    workflow: "archon-build-queue",
    intervalSeconds: 1800,
    overlap: "skip",
    capacity: 2,
    isolation: "worktree",
    resource: (repo) => `forge:${repo.host}/${repo.path}:build`,
    inputs: (repo, self) => ({ repo_host: repo.host, repo_path: repo.path, build_queue_binding: self }),
  },
  "merge-queue": {
    workflow: "archon-merge-queue",
    intervalSeconds: 1800,
    overlap: "queue",
    capacity: 1,
    // The pack's example leaves isolation out, but Archon 0.14 requires it.
    isolation: "default",
    resource: (repo) => `forge:${repo.host}/${repo.path}:merge`,
    inputs: (repo, self, sibling) => ({
      repo_host: repo.host,
      repo_path: repo.path,
      merge_queue_binding: self,
      build_queue_binding: sibling("build-queue"),
    }),
  },
  discoveries: {
    workflow: "archon-discoveries",
    intervalSeconds: 14400,
    overlap: "skip",
    capacity: 1,
    isolation: "default",
    resource: (repo) => `discoveries:${repo.host}/${repo.path}`,
    inputs: (repo) => ({ repo_host: repo.host, repo_path: repo.path }),
  },
};

// A project's short name for binding names and resources: its repository's
// name, else its own. A binding name must start with a letter or digit
// (beehaiive/archon/triggers.py NAME).
export function projectSlug(project) {
  const repo = repoFromUrl(project?.repository_url);
  const raw = (repo?.path || project?.name || "").split("/").pop().toLowerCase();
  return raw.replace(/[^a-z0-9._-]+/g, "-").replace(/^[^a-z0-9]+|[^a-z0-9]+$/g, "") || "project";
}

// A binding form filled from a preset for one project.
export function presetBinding(kind, { project, directory, hostId }) {
  const preset = BINDING_PRESETS[kind];
  const repo = repoFromUrl(project?.repository_url) ?? { host: "", path: "" };
  const slug = projectSlug(project);
  const fileFor = (k) => joinPath(directory, `${slug}-${k}.json`);
  const name = `${slug}-${kind}`;
  return {
    name,
    workflow: preset.workflow,
    cwd: project?.default_cwd ?? "",
    // A repository's queue resource needs a repository; without one the
    // project's own name stands in, as it does when no preset is chosen.
    resource: suggestedResource(preset.workflow, project, hostId),
    hostId,
    intervalSeconds: preset.intervalSeconds,
    overlap: preset.overlap,
    capacity: preset.capacity,
    isolation: preset.isolation,
    inputs: preset.inputs(repo, fileFor(kind), fileFor),
  };
}

// How a binding's newest trigger fire went, for its card. `health` is one entry
// of /api/archon/triggers/health. The card puts the fire's time after `lead`
// when there is one. A fire Archon refused is the card's error: nothing else
// says so, since the receipt listing calls it "matched".
export function fireSummary(health) {
  if (!health?.state) return null;
  const detail = health.detail ?? "";
  if (health.state === "stuck") return { tone: "error", lead: "Stuck: Archon refused its last fire", detail };
  return { tone: "muted", lead: health.receivedAt ? "Last fire" : "", detail };
}

export function formatInterval(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "";
  if (seconds % 3600 === 0) return `every ${seconds / 3600} h`;
  if (seconds % 60 === 0) return `every ${seconds / 60} min`;
  return `every ${seconds} s`;
}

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

// The resource a new binding claims unless it shares another's: a preset's
// for a workflow a preset knows, else the workflow on its repository.
export function suggestedResource(workflow, project, hostId) {
  if (!workflow) return "";
  const repo = repoFromUrl(project?.repository_url);
  const preset = Object.values(BINDING_PRESETS).find((p) => p.workflow === workflow);
  if (preset && (repo || preset.perHost)) return preset.resource(repo, hostId);
  return `${workflow}:${repo ? `${repo.host}/${repo.path}` : projectSlug(project)}`;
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
    choices.push({ value, sharedWith: sharing.map((b) => b.name), capacity: capacities.size === 1 ? [...capacities][0] : null });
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
    return { ...input, kind: names ? "binding" : "text", extra: false, value: names && selfPath && value === selfPath ? SELF_BINDING : value };
  });
  for (const [name, value] of Object.entries(rest)) {
    rows.push({ name, required: false, default: null, description: "", kind: "text", extra: declared !== null, value: String(value ?? "") });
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
    options.push({ value: binding.path, label: binding.workflow ? `${binding.name} (${binding.workflow})` : binding.name });
  }
  if (value && !options.some((option) => option.value === value)) options.push({ value, label: `${value} (no such binding)` });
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
