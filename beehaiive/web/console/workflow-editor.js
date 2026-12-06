// The Workflows page's editor for one workflow file. You edit the file as
// text. Each pause in typing redraws the map from the draft, the changes
// against the file on disk are listed under it, and a save goes through only
// when Archon accepts the draft and nobody changed the file since it was opened.
import { plural } from "../format.js";
import { el, notice, replace } from "./dom.js";
import { changeCount, hunks, lineDiff } from "./workflow-diff.js";

// How long typing must pause before the map is drawn from the draft.
const PAUSE = 400;
const MARKS = { same: " ", gone: "-", added: "+" };
const STALE =
  "The file changed on disk after this draft was made, so a save will be refused. " +
  "Copy the draft out, then discard it to start from the new file.";
// Drafts by file while the console stays open, so leaving a workflow's page
// and coming back keeps an unsaved draft.
const drafts = new Map();

const unix = (text) => text.replace(/\r\n/g, "\n");

// Whether an unsaved draft of this file is waiting.
export const hasDraft = (file) => drafts.has(file);

function changesOf(before, after) {
  const diff = lineDiff(before, after);
  const count = changeCount(diff);
  if (!count.added && !count.gone) return { count, view: el("p", { class: "muted" }, "The draft matches the file.") };
  const line = (l) => el("span", { class: `wf-diff-${l.kind}` }, `${MARKS[l.kind]} ${l.text}\n`);
  const hunk = (h) => [
    el("span", { class: "wf-diff-at" }, `Line ${h.old} of the file, line ${h.new} of the draft\n`),
    h.lines.map(line),
  ];
  return { count, view: el("pre", { class: "wf-diff" }, hunks(diff).map(hunk)) };
}

// The character offsets of lines first to last (1-based) in text.
function span(text, first, last) {
  const lines = text.split("\n");
  const upTo = (n) => lines.slice(0, n).reduce((sum, l) => sum + l.length + 1, 0);
  return [upTo(first - 1), Math.max(upTo(first - 1), upTo(last) - 1)];
}

// options: api; map, the saved workflow's map; onDraft(map) with the map of
// each draft that reads cleanly; onIssues(result) with Archon's verdict on a
// draft it would not let through; onSaved(name) after a save, with the name
// the saved file gives the workflow; onClose() when you discard the draft.
export function workflowEditor({ api, map, onDraft, onIssues, onSaved, onClose }) {
  const key = map.file;
  // The file as opened: its text, and the hash a save must start from.
  let base = null;
  let timer = 0;
  let asked = 0;
  let alive = true;
  // The text the map was last drawn from, so node line numbers can be trusted
  // only while the text still matches it.
  let drawn = null;
  const status = el("p", { class: "muted", "aria-live": "polite" });
  const text = el("textarea", {
    class: "wf-source",
    spellcheck: "false",
    wrap: "off",
    "aria-label": `The text of ${map.file}`,
  });
  const summary = el("summary", {}, "What changed");
  const changes = el("div");
  const save = el("button", { type: "button", class: "primary", disabled: true }, "Save");
  const discard = el("button", { type: "button" }, "Discard the draft");
  const body = el("div", { class: "wf-editor-body" }, notice(`Opening ${map.file}...`));
  const element = el(
    "section",
    { class: "panel wf-editor", "aria-label": `Editing ${map.name}` },
    el("div", { class: "row wf-editor-head" }, el("h2", {}, `Editing ${map.file}`), save, discard),
    body,
  );
  const dirty = () => base !== null && text.value !== base.content;

  function refresh() {
    const { count, view } = changesOf(base.content, text.value);
    summary.textContent =
      count.added || count.gone
        ? `What changed: ${plural(count.added, "line")} added, ${count.gone} removed`
        : "What changed: nothing yet";
    replace(changes, view);
    save.disabled = !dirty();
  }

  async function preview() {
    const mine = ++asked;
    const sent = text.value;
    try {
      const mapped = await api.workflowPreview(map.name, sent);
      if (!alive || mine !== asked) return;
      if (mapped.error) {
        status.textContent = `The map shows the last draft that read cleanly. ${mapped.error}`;
        return;
      }
      status.textContent = "";
      drawn = sent;
      onDraft(mapped);
    } catch (error) {
      if (alive && mine === asked) status.textContent = `BeeHAIve could not map the draft: ${error.message}`;
    }
  }

  text.addEventListener("input", () => {
    if (dirty()) drafts.set(key, { content: text.value, baseHash: base.hash });
    else drafts.delete(key);
    refresh();
    clearTimeout(timer);
    timer = setTimeout(preview, PAUSE);
  });

  save.addEventListener("click", async () => {
    save.disabled = true;
    // What you type while Archon checks would not be in the save, and the
    // page reloads from disk after it, so the text holds still until then.
    text.readOnly = true;
    status.textContent = "Archon is checking the draft before it is saved. This takes a few seconds.";
    try {
      const result = await api.saveWorkflow(map.name, text.value, base.hash);
      drafts.delete(key);
      if (alive) onSaved(result.name);
    } catch (error) {
      if (!alive) return;
      text.readOnly = false;
      save.disabled = false;
      if (error.status === 422 && error.data?.issues) {
        onIssues(error.data);
        status.textContent = "Archon would not load this draft, so nothing was saved. Its issues are on the cards.";
      } else if (error.status === 409 && error.data && "hash" in error.data) {
        status.textContent =
          "The file changed on disk since you opened it, so nothing was saved. " +
          "Copy your draft out, then discard it to load the new file.";
      } else {
        status.textContent = `Nothing was saved: ${error.message}`;
      }
    }
  });

  discard.addEventListener("click", () => {
    if (dirty() && !window.confirm("Throw this draft away? Nothing in it has been saved.")) return;
    drafts.delete(key);
    onClose();
  });

  // Leaving the console with an unsaved draft asks first.
  const warn = (event) => {
    if (!dirty()) return;
    event.preventDefault();
    event.returnValue = "";
  };
  window.addEventListener("beforeunload", warn);

  api
    .configFile("archon", `workflows/${map.file}`)
    .then((view) => {
      if (!alive) return;
      if (!view.editable) {
        replace(body, notice(view.reason || "BeeHAIve does not edit this file.", "warn"));
        return;
      }
      const kept = drafts.get(key);
      // A kept draft saves against the file it was made from, so a change
      // made since is refused instead of overwritten.
      base = { content: unix(view.content), hash: kept ? kept.baseHash : view.hash };
      text.value = kept ? kept.content : base.content;
      // The page drew the saved file's map; a kept draft is drawn below.
      drawn = base.content;
      replace(
        body,
        view.warning ? notice(view.warning, "warn") : null,
        kept && kept.baseHash !== view.hash ? notice(STALE, "warn") : null,
        status,
        text,
        el("details", { class: "wf-changes" }, summary, changes),
      );
      refresh();
      if (kept) preview();
    })
    .catch((error) => alive && replace(body, notice(`${map.file} could not be opened: ${error.message}`, "error")));

  return {
    element,
    text: () => text.value,
    dirty,
    // Selects a node's lines, from the comment above it to its last line.
    reveal(node) {
      const [first, , last] = node.lines ?? [];
      if (!first || base === null) return;
      if (text.value !== drawn) {
        status.textContent =
          "The map is behind the text, so its line numbers are out of date. " +
          "Pick the node again once the map has caught up.";
        return;
      }
      const [from, to] = span(text.value, first, last);
      text.focus();
      text.setSelectionRange(from, to);
      const height = parseFloat(getComputedStyle(text).lineHeight) || 18;
      text.scrollTop = Math.max(0, (first - 3) * height);
    },
    dispose() {
      alive = false;
      clearTimeout(timer);
      window.removeEventListener("beforeunload", warn);
    },
  };
}
