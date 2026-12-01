// Pure decisions the Triggers page makes about bindings, presets and stops.
// No DOM here, so node --test covers every rule
// (tests/console-trigger-model.test.mjs).

// "https://github.com/owner/name.git"
//   -> { host: "github.com", path: "owner/name" }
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
  intervalSeconds,
  overlap: "skip",
  capacity: 1,
  isolation: "default",
  resource: (_repo, hostId) => `${workflow}:${hostId}`,
  inputs: () => inputs,
  perHost: true,
});

// The rest are the SDLC pack's schedules, from its README.
export const BINDING_PRESETS = {
  "pbi-refine-queue": pbiQueue("refine"),
  "pbi-build-queue": pbiQueue("build"),
  "pbi-merge-queue": pbiQueue("merge"),
  "pbi-discovery-queue": pbiQueue("discovery", 14400),
  "pbi-upkeep-queue": pbiQueue("upkeep", 86400),
  "worktree-cleanup": perHost("worktree-cleanup", 21600, {
    include_closed: "false",
  }),
  "daily-review": perHost("daily-review", 86400, {}),
  "build-queue": {
    workflow: "archon-build-queue",
    intervalSeconds: 1800,
    overlap: "skip",
    capacity: 2,
    isolation: "worktree",
    resource: (repo) => `forge:${repo.host}/${repo.path}:build`,
    inputs: (repo, self) => ({
      repo_host: repo.host,
      repo_path: repo.path,
      build_queue_binding: self,
    }),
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

// The resource a new binding claims unless it shares another's: a preset's
// for a workflow a preset knows, else the workflow on its repository.
export function suggestedResource(workflow, project, hostId) {
  if (!workflow) return "";
  const repo = repoFromUrl(project?.repository_url);
  const preset = Object.values(BINDING_PRESETS).find((p) => p.workflow === workflow);
  if (preset && (repo || preset.perHost)) return preset.resource(repo, hostId);
  return `${workflow}:${repo ? `${repo.host}/${repo.path}` : projectSlug(project)}`;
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

const starts = (count) => `${count} queued start${count === 1 ? "" : "s"}`;
const shortId = (start) =>
  String(start.requestId || start.receiptId).slice(0, 8);
const sizeOf = (list) => list?.length ?? 0;

function withdrawnLine(withdrawn) {
  const what = starts(withdrawn);
  const them = withdrawn === 1 ? "it" : "them";
  const text = `Withdrew ${what}, so Archon will not start ${them}.`;
  return { tone: "ok", text };
}

// What the stop withdrew, or that it found nothing queued. A stop that could
// not read the receipts found nothing either, but its error says why.
function queueLines(stop) {
  const withdrawn = sizeOf(stop.withdrawn);
  if (withdrawn) return [withdrawnLine(withdrawn)];
  if (stop.error || sizeOf(stop.moved) || sizeOf(stop.failed)) return [];
  return [{ tone: "muted", text: "BeeHAIve found no queued start for it." }];
}

const movedLine = (start) => ({
  tone: "muted",
  text:
    `Start ${shortId(start)} was already ${start.status}` +
    " when BeeHAIve reached it.",
});

const failedLine = (start) => ({
  tone: "error",
  text: `Start ${shortId(start)} is still queued: ${start.error}`,
});

// Only an empty list says nothing is live: null means Archon could not say.
function liveLines(live) {
  if (!Array.isArray(live) || live.length) return [];
  const text = "Nothing it started is still running or paused.";
  return [{ tone: "muted", text }];
}

// What stopping a binding did, as { tone, text } lines. `stop` is the server's
// report: { withdrawn, moved, failed, live, error, warnings }, where live is
// null when Archon could not list the binding's runs.
export function stopLines(stop) {
  if (!stop) return [];
  return [
    ...(stop.error ? [{ tone: "error", text: stop.error }] : []),
    ...queueLines(stop),
    ...(stop.moved ?? []).map(movedLine),
    ...(stop.failed ?? []).map(failedLine),
    ...(stop.warnings ?? []).map((text) => ({ tone: "warn", text })),
    ...liveLines(stop.live),
  ];
}

// Whether a stop has nothing to tell: no start was queued, nothing went wrong
// and Archon says nothing the binding started is still live. Disable all
// keeps a report only for the bindings where one of those is not so.
export function quietStop(stop) {
  const none = (list) => !list?.length;
  return Boolean(
    stop?.stopped &&
      !stop.error &&
      [stop.withdrawn, stop.moved, stop.failed, stop.warnings].every(none) &&
      Array.isArray(stop.live) &&
      stop.live.length === 0,
  );
}

// Why a run a stopped binding started is still live.
export function liveRunNote(run) {
  if (run?.status !== "paused") return run?.status ?? "unknown";
  if (run.pauseCause === "quota") {
    return "paused at the usage limit; " +
      "Archon continues it by itself when the limit resets";
  }
  if (run.pauseCause === "wait") return "paused, waiting for an answer";
  return "paused";
}
