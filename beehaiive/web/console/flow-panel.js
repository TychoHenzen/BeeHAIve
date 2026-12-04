// The run page's flowchart: reads the workflow definitions once, builds the
// flow on every refresh, and keeps which loops the reader opened and which
// round they picked. flowHost and roundPicker also serve the session page.
import { formatCost, plural } from "../format.js";
import { el, replace, section } from "./dom.js";
import { drawEdges, flowChart, tickElapsed } from "./flowchart.js";
import { isLive } from "./model.js";
import { openingRound, readDefinitions, runFlow } from "./run-graph.js";

// How often a running step's "so far" time counts up.
const TICK_MS = 1000;

// Where the reader is in each chart, by the chart's key: how far it is
// scrolled sideways, and which cards' "N more" lists are open.
function placeOf(body) {
  const scroll = new Map();
  const open = new Set();
  for (const box of body.querySelectorAll(".flow-scroll")) {
    scroll.set(box.dataset.key, box.scrollLeft);
    for (const more of box.querySelectorAll("details.flow-more[open]"))
      open.add(`${box.dataset.key} ${more.closest("[data-node]").dataset.node}`);
  }
  return { scroll, open };
}

// A chart drawn again keeps its open lists.
function reopen(body, open) {
  for (const box of body.querySelectorAll(".flow-scroll")) {
    for (const more of box.querySelectorAll("details.flow-more")) {
      if (open.has(`${box.dataset.key} ${more.closest("[data-node]").dataset.node}`)) more.open = true;
    }
  }
}

// A chart drawn again keeps its scroll. A chart new to the box opens scrolled
// to its middle, where its main line runs. This runs after the arrows are
// drawn, because an arrow layer not yet sized counts as 300px wide.
function scrollBack(body, scroll) {
  for (const box of body.querySelectorAll(".flow-scroll")) {
    box.scrollLeft = scroll.get(box.dataset.key) ?? (box.scrollWidth - box.clientWidth) / 2;
  }
}

// A box for charts that redraws their arrows whenever it changes size. Each
// show replaces the charts, so a live page can redraw without losing the
// reader's place.
export function flowHost() {
  const body = el("div", { class: "flow" });
  const redraw = () => body.querySelectorAll(".flow-canvas").forEach(drawEdges);
  const observer = new ResizeObserver(redraw);
  observer.observe(body);
  const ticker = setInterval(() => tickElapsed(body), TICK_MS);
  return {
    body,
    show(...children) {
      const place = placeOf(body);
      replace(body, children);
      const settle = () => {
        reopen(body, place.open);
        redraw();
        scrollBack(body, place.scroll);
      };
      // Settling at once avoids a frame drawn at the wrong scroll; a box not
      // yet on the page has no layout until the next frame.
      if (body.isConnected) settle();
      else requestAnimationFrame(settle);
    },
    stop: () => {
      observer.disconnect();
      clearInterval(ticker);
    },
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
        {
          type: "button",
          class: `flow-round state-${r.state}`,
          title: text,
          "aria-label": text,
          "aria-pressed": String(r === chosen),
          onclick: () => choose(r),
        },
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
    el(
      "div",
      { class: "flow-rounds-head" },
      el("h3", {}, card.name),
      roundPicker(`${card.name} rounds`, card.rounds, round, choose),
    ),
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
  const drawn = flowChart(part, groups, prefix || "run");
  const hidden = part.hidden
    ? el(
        "p",
        { class: "muted small" },
        `${plural(part.hidden, "more step")} skipped because a step before ` +
          `${part.hidden === 1 ? "it" : "them"} did not run or failed.`,
      )
    : null;
  return [drawn, hidden, below];
}

// The panel stays on the page from the first refresh to the last, so the
// reader's scroll survives; it hides while the run has no steps to draw.
// The run page calls update once at a time (views/run.js).
export function flowPanel(ctx) {
  const definitions = new Map();
  const host = flowHost();
  const view = { closed: new Set(), picked: new Map(), render: () => host.show(chart(flow, "", view)) };
  const node = section("Flow", host.body);
  node.hidden = true;
  let flow = null;
  let signature = "";
  return {
    node,
    // cause is the outcome's failure cause, {node, text}, shown on that step.
    async update(run, events, cause) {
      await readDefinitions(ctx.api, definitions, run, events);
      const next = runFlow(run, events, definitions, { live: isLive(run), cause });
      const text = JSON.stringify(next);
      if (text === signature) return;
      signature = text;
      flow = next;
      // Shown before it draws, so the chart opens with a layout to scroll.
      node.hidden = !flow.cards.length;
      view.render();
    },
    stop: host.stop,
  };
}
