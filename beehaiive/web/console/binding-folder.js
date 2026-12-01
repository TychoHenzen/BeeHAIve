// The folder a binding's runs start in: one of Archon's projects, or another
// folder typed in by hand.
import { el, replace } from "./dom.js";
import { label } from "./binding-controls.js";
import { projectForFolder } from "./binding-model.js";

const OTHER_FOLDER = "@folder";
const FOLDER_HINT = "A checkout that is not one of Archon's projects.";

export function folderPicker(projects) {
  const first = projects[0]?.id ?? OTHER_FOLDER;
  const project = el("select", {});
  const folder = el("input", {
    type: "text",
    placeholder: "C:\\path\\to\\checkout",
  });
  const field = label("Folder", folder, FOLDER_HINT);
  const chosen = () => projects.find((p) => p.id === project.value) ?? null;
  const render = (selected) => {
    replace(project, projectOptions(projects, selected));
    field.hidden = selected !== OTHER_FOLDER;
  };
  // Show the project whose folder cwd is, else cwd as another folder.
  const show = (cwd) => {
    const owner = projectForFolder(projects, cwd);
    render(owner?.id ?? (cwd ? OTHER_FOLDER : first));
    folder.value = owner ? "" : (cwd ?? "");
  };
  const showFolderField = () => {
    field.hidden = project.value !== OTHER_FOLDER;
  };
  const cwd = () => chosen()?.default_cwd ?? folder.value.trim();
  render(first);
  return { project, folder, field, chosen, cwd, show, showFolderField };
}

const projectOptions = (projects, selected) => [
  ...projects.map((p) =>
    el("option", { value: p.id, selected: p.id === selected }, p.name),
  ),
  el(
    "option",
    { value: OTHER_FOLDER, selected: selected === OTHER_FOLDER },
    "Another folder...",
  ),
];
