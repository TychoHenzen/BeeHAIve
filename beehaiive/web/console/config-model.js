// Rules for the Config page that need no DOM, so node --test covers them.

export const CONFIG_TABS = [
  { id: "instructions", title: "Instructions" },
  { id: "memory", title: "Memory" },
  { id: "skills", title: "Skills" },
  { id: "agents", title: "Agents and commands" },
  { id: "hooks", title: "Hooks" },
  { id: "plugins", title: "Plugins" },
  { id: "mcp", title: "MCP servers" },
  { id: "settings", title: "Settings" },
  { id: "archon", title: "Archon" },
];

// A new file's name: what the server's rules accept for one path segment, kept
// to plain characters so it also works as a skill or agent name.
export const NEW_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

export const fileKey = (source, path) => `${source}\n${path}`;

function entryText(entry) {
  return [entry.title, entry.description, entry.path, ...(entry.badges ?? [])].filter(Boolean).join("\n").toLowerCase();
}

// The groups and entries that hold every word of the filter. A word may match
// the group (its title or folder) or the entry (title, description, path,
// badges, or one of its files), so "beehaive pipeline" finds BeeHAIve's
// memory about the pipeline.
export function filterGroups(groups, text) {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return groups;
  const out = [];
  for (const group of groups) {
    const head = [group.title, group.detail].filter(Boolean).join("\n").toLowerCase();
    const holds = (entry) => {
      const texts = [entryText(entry), ...(entry.children ?? []).map(entryText)];
      return words.every((word) => head.includes(word) || texts.some((t) => t.includes(word)));
    };
    const entries = group.entries.filter(holds);
    if (entries.length > 0) out.push({ ...group, entries });
  }
  return out;
}

// A file's text as a textarea holds it. A textarea reports every line break as
// \n, so comparing against the raw CRLF text would call an untouched file
// changed. The server puts the file's own line endings back on save.
export const editorText = (content) => content.replace(/\r\n?/g, "\n");

const bareName = (raw) => raw.trim().replace(/\.md$/i, "");

// The path a new file gets in a group's folder, or null for a name the server
// would refuse. A skill is a folder with its SKILL.md.
export function newFilePath(create, raw) {
  const name = bareName(raw);
  if (!NEW_NAME.test(name)) return null;
  return create.kind === "skill" ? `${create.dir}/${name}/SKILL.md` : `${create.dir}/${name}.md`;
}

export function newFileText(kind, raw) {
  const name = bareName(raw);
  switch (kind) {
    case "memory":
      return `---\nname: ${name}\ndescription: \nmetadata:\n  type: project\n---\n\n`;
    case "skill":
      return `---\nname: ${name}\ndescription: \n---\n\n# ${name}\n\n`;
    case "agent":
      return `---\nname: ${name}\ndescription: \n---\n\n`;
    case "command":
      return "---\ndescription: \n---\n\n";
    default:
      return `# ${name}\n\n`;
  }
}

// Where a hook's command or a server's name sits in its file: first as JSON
// writes it (quotes and backslashes escaped), then as typed.
export function findRange(content, find) {
  if (!find) return null;
  for (const needle of [JSON.stringify(find).slice(1, -1), find]) {
    const at = content.indexOf(needle);
    if (at !== -1) return [at, at + needle.length];
  }
  return null;
}

// Whether the selection is this entry or one of its files.
export function holdsSelection(entry, key) {
  if (!key) return false;
  const own = (e) => e.source && e.path && fileKey(e.source, e.path) === key;
  return own(entry) || (entry.children ?? []).some(own);
}
