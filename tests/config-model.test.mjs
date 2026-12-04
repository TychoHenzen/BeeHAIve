import assert from "node:assert/strict";
import { test } from "node:test";

import {
  CONFIG_TABS,
  editorText,
  fileKey,
  filterGroups,
  findRange,
  holdsSelection,
  newFilePath,
  newFileText,
} from "../beehaiive/web/console/config-model.js";

const groups = [
  {
    title: "BeeHAIve",
    detail: "C:\\work\\BeeHAIve",
    entries: [
      { title: "pipeline-output", description: "Keep comments short", path: "a.md", badges: ["feedback"] },
      { title: "archon-home", description: "Where Archon lives", path: "b.md", badges: [] },
    ],
  },
  {
    title: "Plugin tool",
    detail: null,
    entries: [
      {
        title: "tool",
        description: null,
        path: "p.json",
        children: [{ title: "skills/lint/SKILL.md", path: "s.md" }],
      },
    ],
  },
];

test("every tab has an id and a title", () => {
  assert.equal(new Set(CONFIG_TABS.map((t) => t.id)).size, CONFIG_TABS.length);
  assert.ok(CONFIG_TABS.every((t) => t.title));
});

test("a file's text uses the line breaks a textarea reports", () => {
  assert.equal(editorText("a\r\nb\rc\n"), "a\nb\nc\n");
  assert.equal(editorText("plain\n"), "plain\n");
});

test("an empty filter keeps every group", () => {
  assert.equal(filterGroups(groups, "  "), groups);
});

test("each filter word may match the group or the entry", () => {
  const found = filterGroups(groups, "beehaive SHORT");

  assert.deepEqual(
    found.map((g) => g.entries.map((e) => e.title)),
    [["pipeline-output"]],
  );
});

test("a filter word can match an entry's badge or one of its files", () => {
  assert.deepEqual(filterGroups(groups, "feedback")[0].entries.map((e) => e.title), ["pipeline-output"]);
  assert.deepEqual(filterGroups(groups, "lint").map((g) => g.title), ["Plugin tool"]);
  assert.deepEqual(filterGroups(groups, "nothing-matches"), []);
});

test("a new file's path follows its kind", () => {
  const memory = { dir: "projects/x/memory", kind: "memory" };
  const skill = { dir: "skills", kind: "skill" };

  assert.equal(newFilePath(memory, " notes.md "), "projects/x/memory/notes.md");
  assert.equal(newFilePath(skill, "lint"), "skills/lint/SKILL.md");
  for (const bad of ["", "../x", "a/b", ".hidden", "a b", "x".repeat(65)]) {
    assert.equal(newFilePath(memory, bad), null, bad);
  }
});

test("a new file starts from its kind's template", () => {
  assert.match(newFileText("memory", "notes.md"), /^---\nname: notes\n.*\n {2}type: project\n---/s);
  assert.match(newFileText("skill", "lint"), /name: lint[\s\S]*# lint/);
  assert.match(newFileText("agent", "helper"), /^---\nname: helper\ndescription: \n---/);
  assert.equal(newFileText("command", "x"), "---\ndescription: \n---\n\n");
  assert.equal(newFileText("rule", "style"), "# style\n\n");
});

test("a hook command is found as JSON escapes it, then as typed", () => {
  const command = 'bash -c "echo \\"hi\\""';
  const json = JSON.stringify({ command }, null, 2);
  const [start, end] = findRange(json, command);

  assert.equal(json.slice(start, end), JSON.stringify(command).slice(1, -1));
  assert.deepEqual(findRange("name: plain", "plain"), [6, 11]);
  assert.equal(findRange("abc", "zzz"), null);
  assert.equal(findRange("abc", ""), null);
});

test("an entry holds the selection when it or one of its files is open", () => {
  const entry = { source: "user", path: "a.md", children: [{ source: "user", path: "b.md" }] };

  assert.ok(holdsSelection(entry, fileKey("user", "a.md")));
  assert.ok(holdsSelection(entry, fileKey("user", "b.md")));
  assert.ok(!holdsSelection(entry, fileKey("user", "c.md")));
  assert.ok(!holdsSelection(entry, null));
  assert.ok(!holdsSelection({ source: null, path: null }, fileKey("user", "a.md")));
});
