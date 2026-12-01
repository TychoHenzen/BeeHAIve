// The New binding form on the Triggers page. A preset fills every field for
// the chosen project; Custom leaves them for the person.
import { actionButton, el, replace } from "../dom.js";
import { bindingFields, label } from "../binding-fields.js";
import { BINDING_PRESETS, joinPath, presetBinding } from "../binding-model.js";

const PRESET_LABELS = {
  "pbi-refine-queue": "PBI refine queue (every 30 min)",
  "pbi-build-queue": "PBI build queue (every 30 min)",
  "pbi-merge-queue": "PBI merge queue (every 30 min)",
  "pbi-discovery-queue": "PBI discovery queue (every 4 h)",
  "pbi-upkeep-queue": "PBI upkeep queue (daily)",
  "worktree-cleanup": "Worktree cleanup (every 6 h)",
  "daily-review": "Daily review of Archon runs (daily)",
  "build-queue": "SDLC pack build queue (every 30 min)",
  "merge-queue": "SDLC pack merge queue (every 30 min)",
  discoveries: "SDLC pack discoveries (every 4 h)",
};

// Renders the form into slot, starting on the project projectId names. view
// is what the page shares: state ({ directory, identity, saved }), reload()
// and reveal(cwd). A save renders a fresh form.
export function newBindingForm(ctx, page, slot, view, projectId) {
  const { state } = view;
  const preset = el(
    "select",
    { "aria-label": "Preset" },
    Object.keys(BINDING_PRESETS).map((k) => el("option", { value: k }, PRESET_LABELS[k])),
    el("option", { value: "" }, "Custom"),
  );
  const name = el("input", { type: "text", required: true });
  const selfPath = () => (name.value.trim() ? joinPath(state.directory, `${name.value.trim()}.json`) : "");
  const settings = bindingFields(page, { self: null, selfPath, onProject: (project) => apply(project) });

  // A preset fills every field for the chosen project; Custom leaves them.
  function apply(project) {
    if (!preset.value || !project) return false;
    const hostId = settings.fields.hostId.value.trim() || "local";
    const filled = presetBinding(preset.value, { project, directory: state.directory, hostId });
    name.value = filled.name;
    settings.fill(filled, { picked: false });
    return true;
  }

  name.addEventListener("input", () => settings.renamed());
  preset.addEventListener("change", () => apply(settings.project()));
  const first = page.projects.find((p) => p.id === projectId) ?? page.projects[0] ?? null;
  if (!apply(first)) settings.fill({ cwd: first?.default_cwd ?? "", hostId: "local" }, { picked: false });

  const save = actionButton(
    "Save binding",
    async () => {
      if (!state.identity?.runAsUserId) throw new Error("archon trigger whoami did not give a user id.");
      const body = settings.read();
      const { binding, warning } = await ctx.api.createBinding({ ...body, name: name.value.trim(), runAsUserId: state.identity.runAsUserId });
      state.saved = { name: binding.name, rescheduled: false, warning };
      view.reveal(body.cwd);
      await view.reload();
      newBindingForm(ctx, page, slot, view, projectId);
    },
    { tone: "primary" },
  );
  replace(
    slot,
    el(
      "div",
      { class: "binding-form" },
      label("Preset", preset, "Fills the fields with that workflow's usual settings. Change anything before saving."),
      label("Name", name, "The file name and the binding id."),
      settings.labels(),
      el("p", { class: "muted small" }, "Runs as ", el("code", {}, state.identity?.runAsUserId ?? "unknown"), state.identity?.cliIdentity ? ` (${state.identity.cliIdentity})` : ""),
      el(
        "p",
        { class: "muted small" },
        "The PBI queues need gh signed in with push access, and quality-guard installed for build and merge. The SDLC pack's queues need its forge check to pass, a maintainers.json on the default branch and CI. Run each queue once by hand before you schedule it.",
      ),
      el("div", { class: "row" }, save),
    ),
  );
}
