import assert from "node:assert/strict";
import test from "node:test";

import { changeCount, hunks, lineDiff } from "../beehaiive/web/console/workflow-diff.js";

const kinds = (diff) => diff.map((line) => `${line.kind[0]} ${line.text}`);

test("an unchanged file has no changes", () => {
  const diff = lineDiff("a\nb", "a\nb");
  assert.deepEqual(changeCount(diff), { added: 0, gone: 0 });
  assert.deepEqual(hunks(diff), []);
});

test("line endings alone are not a change", () => {
  assert.deepEqual(changeCount(lineDiff("a\r\nb\r\n", "a\nb\n")), { added: 0, gone: 0 });
});

test("a changed line is removed and added, with both line numbers", () => {
  const diff = lineDiff("a\nb\nc", "a\nB\nc");
  assert.deepEqual(kinds(diff), ["s a", "g b", "a B", "s c"]);
  assert.deepEqual(
    diff.map((line) => [line.old, line.new]),
    [
      [1, 1],
      [2, null],
      [null, 2],
      [3, 3],
    ],
  );
});

test("lines the two versions share between changes stay unchanged", () => {
  const diff = lineDiff("x\nkeep\ny", "keep\nz");
  assert.deepEqual(kinds(diff), ["g x", "s keep", "g y", "a z"]);
});

test("hunks keep three lines around a change and join changes that are close", () => {
  const before = Array.from({ length: 20 }, (_, i) => `line ${i + 1}`).join("\n");
  const after = before.replace("line 2\n", "line two\n").replace("line 5\n", "line five\n").replace("line 18", "x");
  const found = hunks(lineDiff(before, after));
  assert.equal(found.length, 2);
  assert.deepEqual([found[0].old, found[0].new, found[0].lines.length], [1, 1, 10]);
  assert.deepEqual([found[1].old, found[1].new], [15, 15]);
});

test("a hunk that starts with an added line knows where it goes in the old file", () => {
  const found = hunks(lineDiff("a", "z\na"), 0);
  assert.deepEqual([found[0].old, found[0].new], [1, 1]);
  const end = hunks(lineDiff("a", "a\nz"), 0);
  assert.deepEqual([end[0].old, end[0].new], [2, 2]);
});

test("a file pasted over whole is removed and added without comparing every pair", () => {
  const before = Array.from({ length: 2100 }, (_, i) => `old ${i}`).join("\n");
  const after = Array.from({ length: 2100 }, (_, i) => `new ${i}`).join("\n");
  assert.deepEqual(changeCount(lineDiff(before, after)), { added: 2100, gone: 2100 });
});
