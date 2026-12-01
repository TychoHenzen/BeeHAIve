// Small builders the binding form's controls share.
import { el } from "./dom.js";

// A hint that is already an element keeps its own class, so it can turn into
// a warning.
export function label(text, control, hint) {
  const title = el("span", {}, text);
  return el("label", { class: "field" }, title, control, hintOf(hint));
}

function hintOf(hint) {
  if (hint instanceof Node) return hint;
  return hint ? el("span", { class: "muted small" }, hint) : null;
}

export const options = (choices, selected) =>
  choices.map(({ value, label: text }) =>
    el("option", { value, selected: value === selected }, text),
  );

// A select whose choices are fixed words, each shown as itself.
export const fixedSelect = (values, selected) =>
  el(
    "select",
    {},
    options(values.map((value) => ({ value, label: value })), selected),
  );
