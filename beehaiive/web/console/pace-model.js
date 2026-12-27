// What the side bar's pace monitor says, from GET /api/pace: how the weekly
// pace gates would hold sessions now, and how much Claude's recent holds slowed work.
import { formatAgo, formatDuration } from "../format.js";

// Each gate state: its tone (the meter's and the dot's color, see console.css)
// and the word the card prints beside the dot, so the state never rests on
// color alone.
const STATES = {
  "no-lead": { tone: "clear", status: "No holds" },
  ramping: { tone: "ramping", status: "Ramping" },
  capped: { tone: "capped", status: "At cap" },
  pacing: { tone: "ramping", status: "Would hold" },
  off: { tone: "off", status: "Off" },
  "no-feed": { tone: "unknown", status: "No usage feed" },
  unreadable: { tone: "unknown", status: "Unreadable" },
};
const PACING = new Set(["no-lead", "ramping", "capped", "pacing"]);

// What each quiet state means, for the card's line where the hold would be.
const QUIET_TEXT = {
  off: "Pacing is switched off, so no session is held.",
  "no-feed": "Token Monitor's usage feed is missing or stale, so every call passes.",
};

// 37 -> "37%", 28.72 -> "28.7%".
export function percent(value) {
  const rounded = Math.round(value * 10) / 10;
  return `${Number.isInteger(rounded) ? rounded : rounded.toFixed(1)}%`;
}

function seconds(value) {
  return `${Math.round(value)}s`;
}

// The hold per batch for each model, models with the same hold named
// together: "opus, fable 52s, sonnet 26s, haiku 10s".
export function modelHolds(holdSeconds) {
  const groups = new Map();
  for (const [model, hold] of Object.entries(holdSeconds ?? {})) {
    const key = seconds(hold);
    groups.set(key, [...(groups.get(key) ?? []), model]);
  }
  if (groups.size === 1) return `${[...groups.keys()][0]} for every model`;
  return [...groups].map(([hold, models]) => `${models.join(", ")} ${hold}`).join(", ");
}

// The longest hold a batch waits now, which is the most expensive model's.
function longestHold(holdSeconds) {
  return Math.max(0, ...Object.values(holdSeconds ?? {}));
}

// How much the last half hour's holds slowed the work between them. slowdown
// is measuredHeld / (measuredHeld + worked), counting only the holds of
// sessions whose work was seen, so work took 1 / (1 - slowdown) times as long.
export function slowdownView(recent) {
  const window = formatDuration(recent?.windowSeconds ?? 0).replace(/m 00s$/, " min");
  if (!recent || recent.heldSeconds === 0) {
    return { text: "No slowdown", note: `No session held in the last ${window}.` };
  }
  if (typeof recent.slowdown !== "number") {
    return {
      text: "Slowdown not measured yet",
      note: `Sessions held, but none of their work was seen in the last ${window}.`,
    };
  }
  const share = Math.round(recent.slowdown * 100);
  const factor = recent.slowdown < 0.99 ? ` and work took ${(1 / (1 - recent.slowdown)).toFixed(1)}x as long` : "";
  const streams = recent.streams === 1 ? "1 session or helper" : `${recent.streams} sessions and helpers`;
  const holding = recent.holding ? `, ${recent.holding} holding now` : "";
  return {
    text: `Slows work ${share}%`,
    note:
      `Last ${window}: ${streams} held ${formatDuration(recent.heldSeconds)}${holding}. ` +
      `Between holds they worked ${formatDuration(recent.workedSeconds)} against ` +
      `${formatDuration(recent.measuredHeldSeconds)} held, so ${share}% of their time went to holds${factor}.`,
  };
}

function resetText(resetsAt, nowMs) {
  const at = Date.parse(resetsAt);
  if (Number.isNaN(at)) return "";
  const when = new Date(at).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  return `${when}, in ${formatDuration((at - nowMs) / 1000)}`;
}

// The card for one reading, or null when there is no gate to show: the hook
// is not installed, or the server has no pace route.
export function paceView(reading, nowMs) {
  const gate = reading?.gate;
  const state = STATES[gate?.state];
  if (!state) return null;
  const slowdown = reading.recent ? slowdownView(reading.recent) : null;
  const measured = slowdown ? [["Slowdown", slowdown.note]] : [];
  const view = { ...state, meter: null, limits: "", hold: "", slowdown: slowdown?.text, details: measured };
  if (gate.state === "unreadable") {
    const why = ["Why", gate.detail ?? ""];
    return { ...view, hold: "BeeHAIve could not read the gate's status.", details: [why, ...measured] };
  }
  if (!PACING.has(gate.state)) return { ...view, hold: QUIET_TEXT[gate.state] };
  const perTool = typeof gate.holdSeconds === "number";
  const longest = perTool ? gate.holdSeconds : longestHold(gate.holdSeconds);
  const interval = perTool ? "after a tool call" : "per batch";
  return {
    ...view,
    meter: { used: gate.usedPercent, even: gate.evenPercent, cap: gate.capPercent },
    limits: `${percent(gate.usedPercent)} used, even ${percent(gate.evenPercent)}, cap ${percent(gate.capPercent)}`,
    hold: longest > 0 ? `${seconds(longest)} hold ${interval}` : `No hold ${interval}`,
    details: [
      ...(!perTool ? [["Hold per batch", `${modelHolds(gate.holdSeconds)}, at most ${seconds(gate.holdMaxSeconds)}`]] : []),
      ...measured,
      ["Weekly reset", resetText(gate.resetsAt, nowMs)],
      ...(gate.updatedAt ? [["Usage feed", `Updated ${formatAgo(gate.updatedAt, nowMs)}`]] : []),
    ],
  };
}

export function paceViews(reading, nowMs) {
  const sources = [
    ["claude", "Claude Code", reading],
    ["codex", "Codex", reading?.codex],
  ];
  return sources.flatMap(([id, name, source]) => {
    const view = paceView(source, nowMs);
    return view ? [{ id, name, ...view }] : [];
  });
}
