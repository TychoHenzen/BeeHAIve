// How often and how a binding's runs start, and which machine drains them.
import { el } from "./dom.js";
import { fixedSelect, label } from "./binding-controls.js";
import { intervalParts, intervalSeconds } from "./binding-model.js";

const OVERLAP_HINT =
  "skip drops a start while the resource is full; queue waits for a slot.";
const ISOLATION_HINT =
  "worktree gives each run its own checkout; default uses the project's " +
  "setting.";
const HOST_HINT = "Names this machine to archon trigger drain.";

// The host field offers every host id another binding uses.
export function runSettings(bindings) {
  const hosts = ["local", ...bindings.map((b) => b.hostId).filter(Boolean)];
  const hostList = `hosts-${Math.random().toString(36).slice(2)}`;
  const hostOptions = [...new Set(hosts)].map((value) =>
    el("option", { value }),
  );
  return {
    amount: el("input", { type: "number", min: "1", step: "any", value: "30" }),
    unit: fixedSelect(["minutes", "hours"], "minutes"),
    overlap: fixedSelect(["skip", "queue"], "skip"),
    isolation: fixedSelect(["worktree", "default", "in-place"], "worktree"),
    hostId: el("input", { type: "text", value: "local", list: hostList }),
    hosts: el("datalist", { id: hostList }, hostOptions),
  };
}

export function fillRunSettings(settings, values) {
  const { amount, unit } = intervalParts(values.intervalSeconds);
  settings.amount.value = String(amount);
  settings.unit.value = unit;
  settings.overlap.value = values.overlap ?? "skip";
  settings.isolation.value = values.isolation ?? "worktree";
  settings.hostId.value = values.hostId ?? "local";
}

export const intervalOf = ({ amount, unit }) =>
  intervalSeconds({ amount: amount.value, unit: unit.value });

export const intervalLabel = ({ amount, unit }) =>
  label("Every", el("span", { class: "inline-fields" }, amount, unit));

export const runLabels = ({ overlap, isolation, hostId, hosts }) => [
  label("Overlap", overlap, OVERLAP_HINT),
  label("Isolation", isolation, ISOLATION_HINT),
  label("Host id", el("span", {}, hostId, hosts), HOST_HINT),
];
