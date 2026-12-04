// A binding's Inputs fieldset: one field per input its workflow declares, a
// list of bindings for an input that names another binding's file, and the
// file's other inputs kept as they are until the person removes them.
import { el, notice, replace } from "./dom.js";
import { bindingInputOptions, bindingInputs, inputRows, SELF_BINDING } from "./binding-model.js";

const options = (choices, selected) =>
  choices.map(({ value, label: text }) => el("option", { value, selected: value === selected }, text));

// self is the binding's name (null while it has none), selfPath() its file
// ("" while it has no name).
export function inputsFieldset(bindings, { self, selfPath }) {
  const slot = el("fieldset", {});
  // workflow: the chosen one's name. declared: its inputs, or null while they
  // are not known. listed: whether the folder's workflows have been listed.
  const shown = { workflow: "", declared: null, listed: false, rows: [] };

  function render() {
    replace(
      slot,
      el("legend", {}, "Inputs"),
      shown.declared === null && shown.workflow && shown.listed
        ? notice("This workflow's inputs are not known here, so the file's inputs show as they are.")
        : null,
      shown.rows.length
        ? null
        : notice(shown.workflow ? "This workflow takes no inputs." : "Pick a workflow to see its inputs."),
      shown.rows.map(inputRow),
    );
  }

  function inputRow(row) {
    const name = el(
      "span",
      {},
      el("code", {}, row.name),
      row.required ? el("span", { class: "required" }, " required") : null,
    );
    let control;
    if (row.kind === "binding") {
      const file = selfPath().split(/[\\/]/).pop();
      const choices = bindingInputOptions(bindings, { self, required: row.required, value: row.value }).map((choice) =>
        choice.value === SELF_BINDING && file ? { ...choice, label: `This binding (${file})` } : choice,
      );
      control = el("select", { onchange: (event) => (row.value = event.target.value) }, options(choices, row.value));
    } else {
      const placeholder =
        row.default !== null && row.default !== undefined
          ? `default: ${row.default || "(empty)"}`
          : row.required
            ? "required"
            : "";
      control = el(
        "input",
        { type: "text", value: row.value, placeholder, oninput: (event) => (row.value = event.target.value) },
      );
    }
    const remove = row.extra
      ? el(
          "button",
          {
            type: "button",
            class: "linklike",
            onclick: () => ((shown.rows = shown.rows.filter((r) => r !== row)), render()),
          },
          "Remove",
        )
      : null;
    const hint = row.extra
      ? `Not an input of ${shown.workflow}. Kept as the file has it.`
      : row.description || (row.kind === "binding" ? "Another binding's file." : "");
    return el(
      "label",
      { class: "field" },
      name,
      control,
      el("span", { class: "muted small" }, hint, remove ? " " : null, remove),
    );
  }

  return {
    slot,
    // The rows for the workflow's declared inputs, keeping the values given.
    rebuild({ workflow, declared, listed }, values) {
      Object.assign(shown, { workflow, declared, listed, rows: inputRows(declared, values, selfPath()) });
      render();
    },
    values: () => bindingInputs(shown.rows, selfPath()),
    missing: () => shown.rows.filter((row) => row.required && !String(row.value ?? "").trim()).map((row) => row.name),
    // The binding's own file moved (a new name), so rows that point at it say so.
    render,
  };
}
