// The workflow a binding runs: a select of the workflows Archon lists for the
// binding's folder, and a note with the chosen one's summary.
import { el, replace } from "./dom.js";
import { options } from "./binding-controls.js";
import { workflowInputs, workflowSummary } from "./model.js";

// Each folder's workflows, fetched once per page.
export function workflowCache(api) {
  const kept = new Map();
  return (cwd) => {
    if (!kept.has(cwd)) kept.set(cwd, listWorkflows(api, cwd, kept));
    return kept.get(cwd);
  };
}

function listWorkflows(api, cwd, kept) {
  const loading = api
    .workflows(cwd)
    .then((listing) =>
      (listing.workflows ?? [])
        .map((entry) => entry.workflow)
        .sort((a, b) => a.name.localeCompare(b.name)),
    );
  loading.catch(() => kept.delete(cwd));
  return loading;
}

// workflowsFor(cwd) resolves to a folder's workflows. onPick() runs after the
// person picks another workflow.
export function workflowPicker(workflowsFor, onPick) {
  const state = { name: "", listed: null, error: null, loads: 0 };
  const select = el("select", { required: true });
  const note = el("span", { class: "muted small" });
  const chosen = () => state.listed?.find((w) => w.name === state.name);

  function render() {
    replace(select, options(workflowChoices(state), state.name));
    replace(note, noteText(state.error, chosen()));
  }

  // Lists the folder's workflows. Resolves true once they are shown, and
  // false when there is no folder or another load started meanwhile.
  async function load(cwd) {
    const ticket = ++state.loads;
    Object.assign(state, { listed: null, error: null });
    render();
    if (!cwd) return false;
    const outcome = await listing(workflowsFor, cwd);
    if (ticket !== state.loads) return false;
    Object.assign(state, outcome);
    render();
    return true;
  }

  select.addEventListener("change", () => {
    state.name = select.value;
    render();
    onPick();
  });

  return {
    select,
    note,
    load,
    name: () => state.name,
    // The workflow a binding runs; the next load() shows it.
    set: (name) => {
      state.name = name;
    },
    declared: () => {
      const workflow = chosen();
      return workflow ? workflowInputs(workflow) : null;
    },
    listed: () => state.listed !== null,
  };
}

async function listing(workflowsFor, cwd) {
  try {
    return { listed: await workflowsFor(cwd), error: null };
  } catch (error) {
    return { listed: [], error: error.message };
  }
}

// The listed workflows, led by the picked one when the folder lacks it, or by
// a prompt while none is picked.
function workflowChoices({ name, listed }) {
  const known = (listed ?? []).map((w) => ({ value: w.name, label: w.name }));
  const lead = name ? missingChoice(name, listed) : promptChoice(listed);
  return lead ? [lead, ...known] : known;
}

function missingChoice(name, listed) {
  if (listed?.some((w) => w.name === name)) return null;
  const text = listed ? `${name} (not found in this folder)` : name;
  return { value: name, label: text };
}

const promptChoice = (listed) => ({
  value: "",
  label: listed ? "Pick a workflow" : "Loading workflows...",
});

function noteText(error, chosen) {
  if (error) return `Archon did not list this folder's workflows: ${error}`;
  return chosen ? workflowSummary(chosen.description) : "";
}
