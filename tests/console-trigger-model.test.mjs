import assert from "node:assert/strict";
import { test } from "node:test";

import {
  BINDING_PRESETS,
  fireSummary,
  formatInterval,
  joinPath,
  liveRunNote,
  presetBinding,
  quietStop,
  repoFromUrl,
  stopLines,
  suggestedResource,
} from "../beehaiive/web/console/trigger-model.js";

test("repoFromUrl reads https and ssh remotes", () => {
  assert.deepEqual(repoFromUrl("https://github.com/TychoHenzen/BeeHAIve.git"), {
    host: "github.com",
    path: "TychoHenzen/BeeHAIve",
  });
  assert.deepEqual(repoFromUrl("git@github.com:o/r.git"), { host: "github.com", path: "o/r" });
  assert.equal(repoFromUrl("not a url"), null);
  assert.equal(repoFromUrl(undefined), null);
});

test("joinPath keeps the folder's own separator", () => {
  assert.equal(joinPath("C:\\Users\\me\\.archon\\triggers", "a.json"), "C:\\Users\\me\\.archon\\triggers\\a.json");
  assert.equal(joinPath("/home/me/triggers/", "a.json"), "/home/me/triggers/a.json");
});

test("a build queue preset names its own file and the repository", () => {
  const project = {
    name: "BeeHAIve",
    default_cwd: "C:\\src\\BeeHAIve",
    repository_url: "https://github.com/o/BeeHAIve",
  };
  const filled = presetBinding("build-queue", { project, directory: "C:\\h\\triggers", hostId: "local" });
  assert.equal(filled.name, "beehaive-build-queue");
  assert.equal(filled.workflow, "archon-build-queue");
  assert.equal(filled.resource, "forge:github.com/o/BeeHAIve:build");
  assert.equal(filled.cwd, "C:\\src\\BeeHAIve");
  assert.deepEqual(filled.inputs, {
    repo_host: "github.com",
    repo_path: "o/BeeHAIve",
    build_queue_binding: "C:\\h\\triggers\\beehaive-build-queue.json",
  });
});

test("a merge queue preset points at its sibling build queue", () => {
  const project = { name: "x", default_cwd: "/x", repository_url: "git@github.com:o/x.git" };
  const filled = presetBinding("merge-queue", { project, directory: "/t", hostId: "local" });
  assert.equal(filled.overlap, "queue");
  assert.equal(filled.isolation, "default");
  assert.equal(filled.inputs.merge_queue_binding, "/t/x-merge-queue.json");
  assert.equal(filled.inputs.build_queue_binding, "/t/x-build-queue.json");
});

test("the cleanup and daily review presets are per machine and every preset has a workflow", () => {
  const filled = presetBinding("worktree-cleanup", { project: { name: "My Repo!" }, directory: "/t", hostId: "pc1" });
  assert.equal(filled.workflow, "worktree-cleanup");
  assert.equal(filled.resource, "worktree-cleanup:pc1");
  assert.equal(filled.name, "my-repo-worktree-cleanup");
  assert.deepEqual(filled.inputs, { include_closed: "false" });
  const project = {
    name: "archon-home",
    default_cwd: "C:\\src\\archon-home",
    repository_url: "https://github.com/o/archon-home",
  };
  const review = presetBinding("daily-review", { project, directory: "/t", hostId: "pc1" });
  assert.deepEqual(
    [
      review.name,
      review.workflow,
      review.resource,
      review.intervalSeconds,
      review.capacity,
      review.overlap,
      review.isolation,
      review.cwd,
    ],
    [
      "archon-home-daily-review",
      "daily-review",
      "daily-review:pc1",
      86400,
      1,
      "skip",
      "default",
      "C:\\src\\archon-home",
    ],
  );
  assert.deepEqual(review.inputs, {});
  assert.equal(
    presetBinding("discoveries", { project: { name: "--" }, directory: "/t", hostId: "h" }).name,
    "project-discoveries",
  );
  assert.equal(filled.cwd, "");
  for (const preset of Object.values(BINDING_PRESETS)) {
    assert.match(preset.workflow, /^[a-z][a-z0-9-]+$/);
    assert.ok(preset.intervalSeconds >= 60);
  }
  assert.equal(
    presetBinding("discoveries", { project: null, directory: "/t", hostId: "h" }).name,
    "project-discoveries",
  );
});

test("each pbi queue preset gets its own resource, one run at a time and no inputs", () => {
  const project = {
    name: "CardCleaner",
    default_cwd: "C:\\src\\cc",
    repository_url: "https://github.com/o/CardCleaner",
  };
  const filled = ["refine", "build", "merge", "discovery", "upkeep"].map((queue) =>
    presetBinding(`pbi-${queue}-queue`, { project, directory: "C:\\h\\triggers", hostId: "local" }),
  );
  assert.deepEqual(
    filled.map(({ name, workflow, resource, intervalSeconds }) => [name, workflow, resource, intervalSeconds]),
    [
      ["cardcleaner-pbi-refine-queue", "pbi-refine-queue", "pbi:github.com/o/CardCleaner:refine", 1800],
      ["cardcleaner-pbi-build-queue", "pbi-build-queue", "pbi:github.com/o/CardCleaner:build", 1800],
      ["cardcleaner-pbi-merge-queue", "pbi-merge-queue", "pbi:github.com/o/CardCleaner:merge", 1800],
      ["cardcleaner-pbi-discovery-queue", "pbi-discovery-queue", "pbi:github.com/o/CardCleaner:discovery", 14400],
      ["cardcleaner-pbi-upkeep-queue", "pbi-upkeep-queue", "pbi:github.com/o/CardCleaner:upkeep", 86400],
    ],
  );
  for (const binding of filled) {
    assert.equal(binding.capacity, 1);
    assert.equal(binding.overlap, "skip");
    assert.equal(binding.isolation, "worktree");
    assert.equal(binding.cwd, "C:\\src\\cc");
    assert.deepEqual(binding.inputs, {});
  }
});

test("the suggested resource follows a preset, else the workflow on the repository", () => {
  const project = { name: "CardCleaner", repository_url: "https://github.com/o/CardCleaner.git" };
  assert.equal(suggestedResource("pbi-build-queue", project, "local"), "pbi:github.com/o/CardCleaner:build");
  assert.equal(suggestedResource("worktree-cleanup", { name: "x" }, "pc1"), "worktree-cleanup:pc1");
  assert.equal(suggestedResource("my-flow", project, "local"), "my-flow:github.com/o/CardCleaner");
  assert.equal(suggestedResource("pbi-build-queue", { name: "No Repo" }, "local"), "pbi-build-queue:no-repo");
  assert.equal(suggestedResource("", project, "local"), "");
});

test("a repository preset on a project without a repository claims the project's own resource", () => {
  const filled = presetBinding(
    "pbi-refine-queue",
    { project: { name: ".archon", default_cwd: "C:\\a" }, directory: "/t", hostId: "local" },
  );
  assert.equal(filled.resource, "pbi-refine-queue:archon");
});

test("fireSummary makes a refused fire the card's error and leaves the rest quiet", () => {
  const stuck = { state: "stuck", detail: "Archon holds r at capacity 1.", receivedAt: "2026-11-25T18:58:30.267Z" };
  assert.deepEqual(fireSummary(stuck), {
    tone: "error",
    lead: "Stuck: Archon refused its last fire",
    detail: "Archon holds r at capacity 1.",
  });
  assert.deepEqual(
    fireSummary({ state: "ok", detail: "Archon started its workflow.", receivedAt: "2026-11-25T18:58:30.267Z" }),
    {
      tone: "muted",
      lead: "Last fire",
      detail: "Archon started its workflow.",
    },
  );
  assert.deepEqual(fireSummary({ state: "quiet", detail: "No recent fire." }), {
    tone: "muted",
    lead: "",
    detail: "No recent fire.",
  });
  assert.equal(fireSummary(undefined), null);
});

test("formatInterval picks the largest whole unit", () => {
  assert.equal(formatInterval(1800), "every 30 min");
  assert.equal(formatInterval(14400), "every 4 h");
  assert.equal(formatInterval(90), "every 90 s");
  assert.equal(formatInterval(0), "");
  assert.equal(formatInterval(null), "");
});

// A stop that found nothing queued and nothing live.
const QUIET = {
  stopped: true,
  withdrawn: [],
  moved: [],
  failed: [],
  live: [],
  error: null,
  warnings: [],
};
const line = (tone, text) => ({ tone, text });

test("stopLines tells withdrawn, moved and still-queued starts apart", () => {
  const untouched = "Only untouched queued requests can be withdrawn.";
  const unread = "2 of this binding's fires could not be read from Archon.";
  const stop = {
    withdrawn: [{ requestId: "req-1" }, { requestId: "req-2" }],
    moved: [{ requestId: "req-3456789abc", status: "admitted" }],
    failed: [{ requestId: "req-4", error: untouched }],
    live: [{ id: "run-1", status: "running" }],
    error: null,
    warnings: [unread],
  };

  assert.deepEqual(stopLines(stop), [
    line("ok", "Withdrew 2 queued starts, so Archon will not start them."),
    line(
      "muted",
      "Start req-3456 was already admitted when BeeHAIve reached it.",
    ),
    line("error", `Start req-4 is still queued: ${untouched}`),
    line("warn", unread),
  ]);
});

test("stopLines claims nothing is live only when Archon said so", () => {
  const unread = "BeeHAIve could not read this binding's fires.";
  const withdrew = { ...QUIET, withdrawn: [{ requestId: "r" }], live: null };

  assert.deepEqual(stopLines(QUIET), [
    line("muted", "BeeHAIve found no queued start for it."),
    line("muted", "Nothing it started is still running or paused."),
  ]);
  assert.deepEqual(stopLines(withdrew), [
    line("ok", "Withdrew 1 queued start, so Archon will not start it."),
  ]);
  assert.deepEqual(stopLines({ ...QUIET, error: unread, live: null }), [
    line("error", unread),
  ]);
  assert.deepEqual(stopLines(null), []);
});

test("stopLines never says it found nothing while a start is queued", () => {
  const failed = [{ requestId: "req-9", error: "refused" }];
  const stuck = { ...QUIET, stopped: false, failed, live: null };

  assert.deepEqual(stopLines(stuck), [
    line("error", "Start req-9 is still queued: refused"),
  ]);
});

test("quietStop is true only when a stop has nothing to tell", () => {
  const start = [{ requestId: "r" }];
  const telling = [
    { withdrawn: start },
    { live: [{ id: "run-1" }] },
    // Archon could not say what is live, so it may be.
    { live: null },
    { warnings: ["older starts may wait"] },
    { stopped: false, failed: start },
  ];

  assert.equal(quietStop(QUIET), true);
  for (const change of telling) {
    assert.equal(quietStop({ ...QUIET, ...change }), false);
  }
  assert.equal(quietStop(null), false);
});

test("liveRunNote says why a stopped binding's run is still live", () => {
  const paused = (pauseCause) => liveRunNote({ status: "paused", pauseCause });

  assert.equal(liveRunNote({ status: "running" }), "running");
  assert.equal(
    paused("quota"),
    "paused at the usage limit; " +
      "Archon continues it by itself when the limit resets",
  );
  assert.equal(paused("wait"), "paused, waiting for an answer");
  assert.equal(paused(null), "paused");
});
