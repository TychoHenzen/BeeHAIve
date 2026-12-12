// Restart safely: pause the trigger tasks, wait until no run is going,
// restart (the machine, Archon or BeeHAIve), then resume. A fire runs its
// workflow in its own `archon trigger execute` process, so a restart cuts off
// whatever is running. A run cut off that way still holds its binding's
// resource, and every later fire of that binding is skipped until it ends.
// Pause records which tasks it turned off, and Resume turns on only those.
import { actionButton, ago, el, link, notice, replace, short } from "../dom.js";
import { pauseState, restartRuns, restartVerdict } from "../restart-model.js";
import { LIVE_REFRESH_MS, throttled } from "../throttle.js";

// Archon's process check reads the real processes, so it runs on a timer as
// well as on the live feed, which only says when a run's status changes.
const POLL_MS = 20000;
const ORDER = ["running", "starting", "interrupted", "waiting"];
const STATE_TEXT = {
  running: "running",
  starting: "starting",
  waiting: "waiting for an answer",
  interrupted: "interrupted",
};
const STATE_TONE = { running: "running", starting: "running", waiting: "paused", interrupted: "failed" };
const plural = (count, one, many) => `${count} ${count === 1 ? one : many}`;

// A pause or resume answers with the tasks Task Scheduler would not switch.
function throwFailures(result, what) {
  const failed = result?.failed ?? [];
  if (!failed.length) return;
  throw new Error(
    [
      `${plural(failed.length, "task", "tasks")} did not ${what}:`,
      ...failed.map((f) => `${f.name}: ${f.error}`),
    ].join("\n"),
  );
}

// onChange runs after a pause or resume, so the page reloads its tasks and
// the pause and hands them back through show().
export function restartPanel(ctx, { onChange }) {
  const root = el("div", {});
  // tasksError: Task Scheduler did not list its tasks, so which are on is
  // unknown, which is not the same as there being none. pause: what
  // GET /triggers/pause said, or null when it could not be read.
  const state = { shown: false, tasks: null, tasksError: null, pause: null, runs: [], processes: null, error: null };

  async function loadRuns() {
    try {
      const [running, pending, paused, processes] = await Promise.all([
        ctx.api.runs({ status: "running", limit: 50 }),
        ctx.api.runs({ status: "pending", limit: 50 }),
        ctx.api.runs({ status: "paused", limit: 50 }),
        ctx.api.archonProcesses().catch(() => null),
      ]);
      state.runs = [running, pending, paused].flatMap((listing) => listing?.runs ?? []);
      state.processes = processes;
      state.error = null;
    } catch (error) {
      state.error = error.message;
    }
    render();
  }

  const pauseButton = (text, firing) =>
    actionButton(
      text,
      async () => {
        const result = await ctx.api.pauseTriggers();
        await onChange();
        throwFailures(result, "pause");
      },
      {
        confirm:
          `Disable the ${plural(firing, "Archon task that is on", "Archon tasks that are on")}? ` +
          `Runs already going keep going. Nothing new fires until you resume, also after a restart. ` +
          `Resume turns on only these: a binding that is off now stays off.`,
        tone: "primary",
      },
    );

  const resumeButton = (held) =>
    actionButton(
      "Resume triggers",
      async () => {
        const result = await ctx.api.resumeTriggers();
        await onChange();
        throwFailures(result, "switch back on");
      },
      {
        confirm: held
          ? `Turn the ${plural(held, "paused Archon task", "paused Archon tasks")} back on? ` +
            `Each fires again on its own schedule, and one that missed its time while paused fires once soon. ` +
            `Bindings that were off before the pause stay off.`
          : "End the pause? No task is waiting to be turned back on.",
      },
    );

  function controls(pause) {
    if (!pause.paused) {
      if (pause.firing === 0) {
        const none = pause.total === 0 ? "No Windows task fires a binding" : "Every trigger task is off";
        return [notice(`${none}, so nothing starts on its own.`)];
      }
      return [
        el(
          "p",
          {},
          "Pause the triggers first. Runs already going keep going, nothing new starts, " +
            "and this panel says when the last run is done.",
        ),
        el("div", { class: "row" }, pauseButton("Pause triggers", pause.firing)),
      ];
    }
    const since = state.pause.since ? [" ", ago(state.pause.since)] : [];
    const back = pause.held
      ? ` Resume turns ${plural(pause.held, "task", "tasks")} back on.`
      : " No task is waiting to be turned back on.";
    const stillOn = pause.firing
      ? ` ${plural(pause.firing, "task is", "tasks are")} still on and can start a run.`
      : "";
    return [
      el(
        "p",
        { class: "paused-note" },
        "Triggers were paused",
        since,
        ".",
        back,
        stillOn,
        " Enabling, scheduling and firing wait for Resume, also after a restart.",
      ),
      el(
        "div",
        { class: "row" },
        pause.firing ? pauseButton("Pause the rest", pause.firing) : null,
        resumeButton(pause.held),
      ),
    ];
  }

  function verdictLine(pause, verdict, busy) {
    if (verdict === "safe") {
      const after = pause.paused ? " Resume the triggers once it is back up." : "";
      return notice(`Nothing is running and nothing will start. It is safe to restart.${after}`, "ok");
    }
    if (verdict === "unpaused")
      return notice("Nothing is running right now, but a task can start a run at any moment.");
    const going =
      `${plural(busy, "run is", "runs are")} still going, and a restart now would cut ` +
      `${busy === 1 ? "it" : "them"} off mid-step.`;
    return notice(
      pause.firing === 0 ? `${going} This updates as they finish.` : `${going} Pause first so no new run starts.`,
    );
  }

  function runRow({ run, binding, state: runState }) {
    const started = ago(run.started_at);
    return el(
      "li",
      {},
      el(
        "div",
        { class: "item-head" },
        el("span", { class: `pill tone-${STATE_TONE[runState]}` }, STATE_TEXT[runState]),
        link(`/runs/${run.id}`, el("code", {}, short(run.id))),
        el("strong", {}, run.workflow_name ?? "run"),
        binding
          ? el("span", { class: "muted small" }, `from ${binding}`)
          : el("span", { class: "muted small" }, "started by hand"),
        started ? el("span", { class: "muted small" }, "started ", started) : null,
        runState === "interrupted"
          ? actionButton("Cancel run", async () => (await ctx.api.cancel(run.id), loadRuns()), {
              confirm:
                `Cancel run ${short(run.id)}? Archon marks it cancelled` +
                `${binding ? `, so the next fire of ${binding} can start` : ""}.`,
            })
          : null,
      ),
      runState === "interrupted"
        ? el(
            "p",
            { class: "muted small" },
            run.status === "pending"
              ? "No archon process ever picked it up. "
              : "The archon process that ran it is gone. ",
            binding
              ? `It still holds the resource of ${binding}, so every fire of ${binding} is skipped until it ends.`
              : "",
          )
        : null,
    );
  }

  function render() {
    if (!state.shown) return replace(root, notice("Loading..."));
    if (state.tasksError)
      return replace(
        root,
        notice(
          `Task Scheduler did not list the Archon tasks, ` +
            `so this cannot pause them or say which are on: ${state.tasksError}`,
          "error",
        ),
      );
    if (!state.pause)
      return replace(
        root,
        notice("BeeHAIve could not read whether triggers are paused, so this cannot pause or resume them.", "error"),
      );
    const pause = pauseState(state.pause, state.tasks);
    const entries = restartRuns(state.runs, state.processes, Date.now()).sort(
      (a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state),
    );
    const { verdict, busy } = restartVerdict(pause, entries);
    replace(
      root,
      controls(pause),
      state.error ? notice(`Archon did not list its runs: ${state.error}`, "error") : verdictLine(pause, verdict, busy),
      state.processes
        ? null
        : notice("BeeHAIve could not list archon's processes, so a run whose process is gone still shows as running."),
      entries.length ? el("ul", { class: "restart-runs" }, entries.map(runRow)) : null,
    );
  }

  // Live events and the timer share one gate: each read is three run
  // lists and a process list, too much to start again on every event.
  const reader = throttled(loadRuns, LIVE_REFRESH_MS);
  const unsubscribe = ctx.live.subscribe(reader.soon);
  const timer = setInterval(reader.soon, POLL_MS);
  reader.soon();
  return {
    root,
    // tasks: the Archon- tasks, or null with tasksError when Task Scheduler
    // could not list them. pause: the pause record, or null when unreadable.
    show({ tasks, tasksError = null, pause }) {
      Object.assign(state, { shown: true, tasks, tasksError, pause });
      render();
    },
    stop() {
      reader.stop();
      unsubscribe();
      clearInterval(timer);
    },
  };
}
