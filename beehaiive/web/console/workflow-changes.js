// The lines that differ between two versions of a workflow file, drawn as a
// diff with a few lines around each change. The editor shows a draft against
// the file on disk with it, and the Ask Claude panel shows Claude's proposal
// against the text Claude started from.
import { el } from "./dom.js";
import { changeCount, hunks, lineDiff } from "./workflow-diff.js";

const MARKS = { same: " ", gone: "-", added: "+" };

// {count: {added, gone}, view}: view says "same" when nothing differs.
export function changesOf(before, after, same) {
  const diff = lineDiff(before, after);
  const count = changeCount(diff);
  if (!count.added && !count.gone) return { count, view: el("p", { class: "muted" }, same) };
  const line = (l) => el("span", { class: `wf-diff-${l.kind}` }, `${MARKS[l.kind]} ${l.text}\n`);
  const hunk = (h) => [
    el("span", { class: "wf-diff-at" }, `Line ${h.old} before, line ${h.new} after\n`),
    h.lines.map(line),
  ];
  return { count, view: el("pre", { class: "wf-diff" }, hunks(diff).map(hunk)) };
}
