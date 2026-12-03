// The run page's flowchart: reads the workflow definitions once, builds the
// flow on every refresh, and keeps which loops the reader opened and which
// round they picked. flowHost and roundPicker also serve the session page.
import { formatCost, plural } from "../format.js";
import { el, replace, section } from "./dom.js";
import { drawEdges, flowChart } from "./flowchart.js";
import { isLive } from "./model.js";
import { openingRound, runFlow, workflowsNeeded } from "./run-graph.js";

// A box for charts that redraws their arrows whenever it changes size. A
// chart wider than the box opens scrolled to its middle, where its main
// line runs.
export function flowHost() {
  const body = el("div", { class: "flow" });
  const redraw = () => body.querySelectorAll(".flow-canvas").forEach(drawEdges);
  const center = () => body.querySelectorAll(".flow-scroll").forEach((box) => (box.scrollLeft = (box.scrollWidth - box.clientWidth) / 2));
  const observer = new ResizeObserver(redraw);
  observer.observe(body);
  return {
    body,
    show(...children) {
      replace(body, children);
      requestAnimationFrame(() => {
        center();
        redraw();
      });
    },
    stop: () => observer.disconnect(),
  };
}

// One button per round of a loop, or per turn of a session; word names them.
export function roundPicker(label, rounds, chosen, choose, word = "Round") {
  return el(
    "div",
    { class: "flow-round-picker", role: "group", "aria-label": label },
    rounds.map((r) => {
      const text = [`${word} ${r.iteration}`, r.state, formatCost(r.cost)].filter(Boolean).join(", ");
      return el(
        "button",
        { type: "button", class: `flow-round state-${r.state}`, title: text, "aria-label": text, "aria-pressed": String(r === chosen), onclick: () => choose(r) },
        el("span", { class: "dot" }),
        String(r.iteration),
      );
    }),
  );
}

// view holds what the reader chose: { closed: loops they closed, picked:
// the round picked per loop, render: draws the panel again }.
function rounds(card, key, view) {
  const round = card.rounds.find((r) => r.iteration === view.picked.get(key)) ?? openingRound(card.rounds);
  const choose = (r) => {
    view.picked.set(key, r.iteration);
    view.render();
  };
  return el(
    "div",
    { class: "flow-rounds" },
    el("div", { class: "flow-rounds-head" }, el("h3", {}, card.name), roundPicker(`${card.name} rounds`, card.rounds, round, choose)),
    chart(round.flow, `${key}/${round.iteration}`, view),
  );
}

// A chart and, below it, the rounds of each loop that is open. A loop stays
// open until the reader closes it.
function chart(part, prefix, view) {
  const below = [];
  const groups = (card) => {
    const key = `${prefix}/${card.id}`;
    const open = card.rounds.length > 0 && !view.closed.has(key);
    if (open) below.push(rounds(card, key, view));
    const toggle = () => {
      if (!view.closed.delete(key)) view.closed.add(key);
      view.render();
    };
    return { open, toggle };
  };
  const drawn = flowChart(part, groups);
  const hidden = part.hidden ? el("p", { class: "muted small" }, `${plural(part.hidden, "more step")} skipped because a step before ${part.hidden === 1 ? "it" : "them"} did not run or failed.`) : null;
  return [drawn, hidden, below];
}

// ASSUMPTION: the project's definition today still matches the one this run
// used. Archon keeps each run's own copy but its API does not serve it; a
// step a newer definition dropped just follows the step before it.
async function readDefinitions(ctx, definitions, run, events) {
  const cwd = run.metadata?.workflow_source?.origin ?? run.working_path;
  const missing = workflowsNeeded(run, events).filter((name) => !definitions.has(name));
  await Promise.all(
    missing.map(async (name) => {
      const reply = await ctx.api.workflow(name, cwd).catch(() => null);
      definitions.set(name, reply?.workflow ?? null);
    }),
  );
}

export function flowPanel(ctx) {
  const definitions = new Map();
  const host = flowHost();
  const view = { closed: new Set(), picked: new Map(), render: () => host.show(chart(flow, "", view)) };
  let flow = null;
  let signature = "";
  return {
    node: section("Flow", host.body),
    get empty() {
      return !flow?.cards.length;
    },
    // cause is the outcome's failure cause, {node, text}, shown on that step.
    async update(run, events, cause) {
      await readDefinitions(ctx, definitions, run, events);
      const next = runFlow(run, events, definitions, { live: isLive(run), cause });
      const text = JSON.stringify(next);
      if (text === signature) return;
      signature = text;
      flow = next;
      view.render();
    },
    stop: host.stop,
  };
}
