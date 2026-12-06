// The words the Workflows page shows for a node, from its map record. Pure,
// so node --test covers it (tests/console-workflow-model.test.mjs).

// What each kind of node is called on the page.
export const KIND_LABELS = {
  bash: "Script",
  script: "Inline script",
  command: "Agent command",
  prompt: "Agent prompt",
  include: "Runs a workflow",
  loop_group: "Loop",
  loop: "Loop",
  approval: "Approval",
  wait: "Waits",
  cancel: "Cancels",
};

// The first sentence of a comment's first paragraph, cut at `most` letters.
export function firstSentence(text, most = 180) {
  const flat = String(text ?? "")
    .split(/\n\s*\n/)[0]
    .replace(/\s+/g, " ")
    .trim();
  const end = flat.search(/[.!?](\s|$)/);
  const sentence = end === -1 ? flat : flat.slice(0, end + 1);
  return sentence.length > most ? `${sentence.slice(0, most - 3)}...` : sentence;
}

// What a node does, in one line: {text, code}, where code marks shell or
// script text rather than words. A script's own comment says it best; a
// script without one is named by its file and command.
export function whatLine(node) {
  const what = node.what ?? {};
  switch (what.kind) {
    case "script":
      return what.doc
        ? { text: firstSentence(what.doc), code: false }
        : { text: `${what.file} ${what.command ?? ""}`.trim(), code: true };
    case "command":
      return { text: what.title || firstSentence(what.summary) || what.name || "", code: false };
    case "include":
      return { text: `Runs the ${what.workflow} workflow`, code: false };
    case "shell":
    case "inline":
      return { text: what.summary ?? "", code: true };
    case "prompt":
      return { text: what.summary ?? "", code: false };
    default:
      // A loop shows its rounds in a frame of its own.
      return { text: "", code: false };
  }
}

// Where the page shows one workflow.
export const workflowHref = (name) => `#/workflows/${encodeURIComponent(name)}`;

// Items with ", " between them, for el() to append.
export const joined = (items) => items.map((item, i) => [i ? ", " : "", item]);

// Paragraphs of a comment, for a page that shows all of it.
export function paragraphs(text) {
  return String(text ?? "")
    .split(/\n\s*\n/)
    .map((part) => part.replace(/\s+/g, " ").trim())
    .filter(Boolean);
}
