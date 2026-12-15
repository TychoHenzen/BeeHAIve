// The Workflows page. #/workflows lists every workflow; #/workflows/<name>
// shows one as a map, where each card says what its node does and why, a
// side panel says where the picked node's data comes from and goes, and a
// scenario picker follows one path through the workflow's decisions. Its
// editor (workflow-editor.js) redraws the map from a draft as you type.
import { plural } from "../../format.js";
import { el, notice, replace } from "../dom.js";
import { foldSwitch } from "../prefs.js";
import { hasDraft, workflowEditor } from "../workflow-editor.js";
import { workflowGraph } from "../workflow-graph.js";
import { workflowHeader } from "../workflow-head.js";
import { inspector } from "../workflow-inspector.js";
import { workflowList } from "../workflow-list.js";
import { layoutWorkflow } from "../workflow-layout.js";
import { decisionsOf, everyNode, hiddenBy, issuesByNode } from "../workflow-model.js";
import { workflowHref } from "../workflow-text.js";

const PREFIX = "/workflows/";
const SMALLEST = 0.3;
const LARGEST = 1.5;
const NO_ISSUES = () => ({ byNode: new Map(), general: [] });

function mountList(root, ctx) {
  let alive = true;
  replace(root, notice("Reading the workflows..."));
  ctx.api
    .workflowLibrary()
    .then((library) => alive && replace(root, workflowList(library)))
    .catch((error) => alive && replace(root, notice(`BeeHAIve did not answer: ${error.message}`, "error")));
  return () => {
    alive = false;
  };
}

// Pans the map when the reader drags its empty background.
function draggable(stage) {
  stage.addEventListener("pointerdown", (down) => {
    if (down.button !== 0 || down.target.closest(".wf-card, a, button, input, select, summary, pre")) return;
    const from = { x: down.clientX, y: down.clientY, left: stage.scrollLeft, top: stage.scrollTop };
    const move = (event) => {
      stage.scrollLeft = from.left - (event.clientX - from.x);
      stage.scrollTop = from.top - (event.clientY - from.y);
    };
    const stop = () => {
      stage.classList.remove("is-panning");
      stage.removeEventListener("pointermove", move);
    };
    stage.setPointerCapture(down.pointerId);
    stage.classList.add("is-panning");
    stage.addEventListener("pointermove", move);
    stage.addEventListener("pointerup", stop, { once: true });
    stage.addEventListener("pointercancel", stop, { once: true });
  });
}

function mountMap(root, name, params, ctx) {
  let alive = true;
  let map = null;
  let graph = null;
  let picked = null;
  let scale = 1;
  let archon = NO_ISSUES();
  let editor = null;
  const chosen = {};
  const kept = new Map();
  // The includes the reader opened in place, which a redraw opens again.
  const opened = new Set();
  // Each map is read once; a failed read is forgotten so it can be tried again.
  const loadMap = (other) => {
    if (!kept.has(other)) {
      const forget = (error) => {
        kept.delete(other);
        throw error;
      };
      kept.set(other, ctx.api.workflowMap(other).catch(forget));
    }
    return kept.get(other);
  };
  const zoom = el("div", { class: "wf-zoom" });
  const box = el("div", { class: "wf-zoom-box" }, zoom);
  const stage = el("div", { class: "wf-stage" }, box);
  const side = el("aside", { class: "wf-inspector", "aria-label": "The picked node" });
  const problems = el("div", { class: "wf-problems", "aria-live": "polite" });
  const bar = el("div", { class: "wf-bar" });
  const sizeLabel = el("span", { class: "wf-size" }, "100%");
  const editing = el("div", { class: "wf-editing" });
  // Made once, so a redraw of the bar while Archon checks keeps the running
  // check's button and the note its result goes to.
  const checkNote = el("span", { class: "muted", "aria-live": "polite" });
  const check = el("button", { type: "button", onclick: () => runCheck() }, "Check with Archon");
  // Folds the picked node's pane away, so the map gets the page's width.
  // Made once, like the check button, so a redraw of the bar keeps it.
  const layout = el("div", { class: "wf-layout" }, stage, side);
  const details = foldSwitch(
    el("button", { type: "button" }),
    "workflow-details-hidden",
    { shown: "Hide details", hidden: "Show details" },
    (hidden) => {
      layout.classList.toggle("no-details", hidden);
      side.hidden = hidden;
    },
  );
  draggable(stage);

  function applyScale() {
    zoom.style.transform = `scale(${scale})`;
    box.style.width = `${zoom.offsetWidth * scale}px`;
    box.style.height = `${zoom.offsetHeight * scale}px`;
    sizeLabel.textContent = `${Math.round(scale * 100)}%`;
  }
  const sizer = new ResizeObserver(applyScale);
  sizer.observe(zoom);
  const setScale = (value) => {
    scale = Math.min(LARGEST, Math.max(SMALLEST, value));
    applyScale();
  };

  function pick(node, scope) {
    picked?.scope.clear();
    picked = { node, scope };
    scope.pick(node);
    const own = scope.map === map;
    const issues = own ? (archon.byNode.get(node.id) ?? []) : [];
    const edit = editor && own ? () => editor.reveal(node) : null;
    replace(side, inspector(node, scope, issues, (id) => pickId(scope, id), edit));
    if (own) history.replaceState(null, "", `${workflowHref(name)}?node=${encodeURIComponent(node.id)}`);
  }

  function pickId(scope, id) {
    const node = everyNode(scope.map.nodes).find((n) => n.id === id);
    if (!node) return;
    pick(node, scope);
    const card = scope.cards.get(id);
    if (card) reveal(card);
  }

  // Scrolls the map, and nothing around it, until a card is in sight.
  function reveal(card) {
    const at = card.getBoundingClientRect();
    const view = stage.getBoundingClientRect();
    const margin = 40;
    if (at.top < view.top || at.bottom > view.bottom) stage.scrollTop += at.top - view.top - margin;
    if (at.left < view.left || at.right > view.right) stage.scrollLeft += at.left - view.left - margin;
  }

  function draw() {
    graph?.dispose();
    const hidden = hiddenBy(map.nodes, chosen);
    graph = workflowGraph(map, { onPick: pick, loadMap, opened, hidden, issues: archon.byNode });
    replace(zoom, graph.element);
    // Sized now, not when the observer next runs, so a picked card can be
    // scrolled into view straight away.
    applyScale();
    const again = picked?.scope.map === map ? picked.node.id : null;
    picked = null;
    if (again) pickId(graph.scope, again);
  }

  function decision(choice) {
    const select = el(
      "select",
      {
        "aria-label": `Follow ${choice.key}`,
        onchange: () => {
          if (select.value) chosen[choice.key] = select.value;
          else delete chosen[choice.key];
          draw();
        },
      },
      el("option", { value: "" }, "any"),
      choice.values.map((value) => el("option", { value }, value)),
    );
    return el("label", { class: "wf-decision" }, el("code", {}, choice.key), " ", select);
  }

  function showBar() {
    const decisions = decisionsOf(map.nodes);
    const lanes = new Set(
      layoutWorkflow(map.nodes)
        .cells.filter((cell) => cell.opens)
        .map((cell) => cell.opens.split(" = ")[0]),
    );
    const main = decisions.filter((d) => lanes.has(d.key));
    const rest = decisions.filter((d) => !lanes.has(d.key));
    const step = (by) => el("button", { type: "button", onclick: () => setScale(scale + by) }, by > 0 ? "+" : "-");
    const fit = () => setScale(Math.min(1, (stage.clientWidth - 16) / Math.max(1, zoom.offsetWidth)));
    replace(
      bar,
      decisions.length
        ? el(
            "div",
            { class: "wf-scenario" },
            el("span", { class: "muted" }, "Follow one path:"),
            main.map(decision),
            rest.length
              ? el("details", {}, el("summary", {}, plural(rest.length, "more decision")), rest.map(decision))
              : null,
          )
        : null,
      el(
        "div",
        { class: "wf-tools" },
        step(-0.15),
        sizeLabel,
        step(0.15),
        el("button", { type: "button", onclick: fit }, "Fit"),
        details,
        check,
        map.file && !editor ? el("button", { type: "button", onclick: startEditing }, "Edit") : null,
        checkNote,
      ),
    );
  }

  async function runCheck() {
    check.disabled = true;
    checkNote.textContent = "Archon is checking it. This takes a few seconds.";
    try {
      const draft = editor?.dirty() ? editor.text() : null;
      const result =
        draft === null ? await ctx.api.workflowCheck(name) : await ctx.api.workflowCheckDraft(name, draft);
      if (!alive) return;
      // Issues about text you have since changed would land on the wrong cards.
      if ((editor?.dirty() ? editor.text() : null) !== draft) {
        checkNote.textContent = "The draft changed while Archon checked it, so check it again.";
        return;
      }
      archon = issuesByNode(map.nodes, result.issues);
      const errors = result.issues.filter((i) => i.level === "error").length;
      const warnings = result.issues.length - errors;
      if (!result.valid) {
        // Archon decides validity itself, so an invalid workflow can have no
        // issue marked as an error.
        checkNote.textContent = errors
          ? `Archon would not load it: ${plural(errors, "error")}.`
          : "Archon would not load it. Its issues are on the cards and above the map.";
      } else {
        checkNote.textContent = warnings
          ? `Archon loads it, with ${plural(warnings, "warning")} on the cards.`
          : "Archon loads it with no issues.";
      }
      showProblems();
      draw();
    } catch (error) {
      if (alive) checkNote.textContent = `Archon could not check it: ${error.message}`;
    } finally {
      check.disabled = false;
    }
  }

  function startEditing() {
    editor = workflowEditor({
      api: ctx.api,
      map,
      onDraft: (drafted) => {
        map = drafted;
        // Archon's issues and verdict were about the text before this draft.
        archon = NO_ISSUES();
        if (!check.disabled) checkNote.textContent = "";
        showProblems();
        showBar();
        draw();
      },
      onIssues: (result) => {
        archon = issuesByNode(map.nodes, result.issues);
        showProblems();
        draw();
      },
      onSaved: (saved) => {
        const at = picked?.node.id;
        stopEditing();
        kept.delete(name);
        if (saved === name) load(at);
        else location.hash = workflowHref(saved);
      },
      onClose: () => {
        const at = picked?.node.id;
        stopEditing();
        load(at);
      },
    });
    replace(editing, editor.element);
    showBar();
  }

  function stopEditing() {
    editor?.dispose();
    editor = null;
    replace(editing);
  }

  function showProblems() {
    const local = (map.checks ?? []).filter((c) => c.level !== "info");
    const line = (item) =>
      el("li", {}, item.node ? [el("code", {}, item.node), ": "] : "", item.message, item.hint ? ` ${item.hint}` : "");
    const mistakes = `BeeHAIve sees ${plural(local.length, "possible mistake")}`;
    replace(
      problems,
      map.error ? notice(`Archon cannot read this file: ${map.error}`, "error") : null,
      local.length
        ? el("details", { class: "notice warn" }, el("summary", {}, mistakes), el("ul", {}, local.map(line)))
        : null,
      archon.general.length
        ? el("div", { class: "notice warn" }, "Archon says:", el("ul", {}, archon.general.map(line)))
        : null,
    );
  }

  function load(at = params.node) {
    replace(root, notice(`Reading ${name}...`));
    archon = NO_ISSUES();
    checkNote.textContent = "";
    loadMap(name)
      .then((found) => {
        if (!alive) return;
        map = found;
        replace(root, workflowHeader(map), problems, bar, layout, editing);
        const hint = "Pick a node to see why it is there, what it does and where its data goes.";
        replace(side, el("p", { class: "muted" }, hint));
        showProblems();
        showBar();
        draw();
        if (at) pickId(graph.scope, at);
        // A draft you left unsaved opens again with the page.
        if (map.file && hasDraft(map.file)) startEditing();
      })
      .catch((error) => {
        if (!alive) return;
        const back = el("a", { href: "#/workflows" }, "All workflows");
        replace(root, notice(`${name} could not be read: ${error.message}`, "error"), back);
      });
  }

  load();
  return () => {
    alive = false;
    sizer.disconnect();
    graph?.dispose();
    editor?.dispose();
  };
}

export default {
  id: "workflows",
  title: "Workflows",
  nav: true,
  match(path) {
    if (path === "/workflows") return {};
    if (!path.startsWith(PREFIX)) return null;
    try {
      return { name: decodeURIComponent(path.slice(PREFIX.length)) };
    } catch {
      return null;
    }
  },
  mount: (root, params, ctx) => (params.name ? mountMap(root, params.name, params, ctx) : mountList(root, ctx)),
};
