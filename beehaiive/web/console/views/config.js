// Claude Code's and Archon's configuration: every file BeeHAIve knows to look
// for, grouped by tab, with an editor that saves back to disk.
//
// The server decides which files exist here and which are read-only; a save
// sends the hash the editor loaded, so a file another program changed since is
// refused with 409 instead of overwritten.
import {
  CONFIG_TABS,
  editorText,
  fileKey,
  filterGroups,
  findRange,
  holdsSelection,
  newFilePath,
  newFileText,
} from "../config-model.js";
import { el, notice, replace } from "../dom.js";

// Unsaved edits by file. They outlive the page view, so switching files, tabs
// or console pages keeps them; closing or reloading the browser tab asks first.
const drafts = new Map();
window.addEventListener("beforeunload", (event) => {
  if (drafts.size === 0) return;
  event.preventDefault();
  event.returnValue = "";
});

const narrow = window.matchMedia("(max-width: 900px)");

export default {
  id: "config",
  title: "Config",
  nav: true,
  match(path) {
    const found = /^\/config(?:\/([a-z]+))?$/.exec(path);
    if (!found) return null;
    const tab = found[1] ?? CONFIG_TABS[0].id;
    return CONFIG_TABS.some((t) => t.id === tab) ? { tab } : null;
  },
  mount(root, params, ctx) {
    let alive = true;
    const state = {
      listing: null,
      filter: "",
      selected:
        params.source && params.path ? { source: params.source, path: params.path, find: params.find ?? "" } : null,
    };
    // The open file: the server's view of it and what the textarea started from.
    let editor = null;

    const filter = el("input", { type: "search", placeholder: "Filter this tab", "aria-label": "Filter this tab" });
    const notes = el("div", { class: "config-notes" });
    const list = el("div", { class: "config-groups" }, notice("Loading..."));
    const pane = el(
      "section",
      { class: "config-editor panel", "aria-label": "Editor" },
      notice("Pick a file on the left."),
    );
    const tabs = el(
      "nav",
      { class: "chips config-tabs", "aria-label": "Config sections" },
      CONFIG_TABS.map((tab) =>
        el(
          "a",
          {
            class: `chip${tab.id === params.tab ? " active" : ""}`,
            href: `#/config/${tab.id}`,
            "aria-current": tab.id === params.tab ? "page" : null,
          },
          tab.title,
        ),
      ),
    );
    replace(
      root,
      el(
        "div",
        { class: "config" },
        el(
          "div",
          { class: "page-head" },
          el("h1", {}, "Config"),
          el(
            "p",
            { class: "muted" },
            "Claude Code's and Archon's configuration on this machine. " +
              "Save writes the file on disk; sessions read it when they start.",
          ),
        ),
        tabs,
        el("div", { class: "config-body" }, el("aside", { class: "config-list" }, filter, notes, list), pane),
      ),
    );

    filter.addEventListener("input", () => {
      state.filter = filter.value;
      renderList();
    });

    const selectedKey = () => (state.selected ? fileKey(state.selected.source, state.selected.path) : null);

    function remember() {
      const selected = state.selected;
      const query = selected
        ? `?${new URLSearchParams({
            source: selected.source,
            path: selected.path,
            ...(selected.find ? { find: selected.find } : {}),
          })}`
        : "";
      history.replaceState(null, "", `#/config/${params.tab}${query}`);
    }

    async function loadListing() {
      try {
        const listing = await ctx.api.configTab(params.tab);
        if (!alive) return;
        state.listing = listing;
        renderList();
      } catch (error) {
        if (alive) replace(list, notice(error.message, "error"));
      }
    }

    // List

    function renderList() {
      if (!state.listing) return;
      replace(notes, (state.listing.notes ?? []).map((text) => el("p", { class: "muted small" }, text)));
      const groups = filterGroups(state.listing.groups, state.filter);
      replace(
        list,
        groups.length > 0
          ? groups.map(renderGroup)
          : notice(state.filter ? "Nothing matches the filter." : "Nothing here yet."),
      );
    }

    function renderGroup(group) {
      const key = selectedKey();
      const open = group.open || state.filter !== "" || group.entries.some((entry) => holdsSelection(entry, key));
      return el(
        "details",
        { class: "config-group", open },
        el(
          "summary",
          {},
          el("span", { class: "group-title" }, group.title),
          el("span", { class: "count" }, String(group.entries.length)),
        ),
        group.detail ? el("p", { class: "muted small group-detail" }, group.detail) : null,
        group.warning ? el("p", { class: "notice warn small" }, group.warning) : null,
        el("ul", { class: "config-entries" }, group.entries.map((entry) => renderEntry(entry))),
        group.create
          ? el(
              "button",
              { type: "button", class: "linklike small", onclick: () => createIn(group.create) },
              `+ ${group.create.label}`,
            )
          : null,
      );
    }

    function renderEntry(entry) {
      const key = entry.source && entry.path ? fileKey(entry.source, entry.path) : null;
      const find = entry.find ?? "";
      const current = state.selected && key === selectedKey() && find === (state.selected.find ?? "");
      const body = [
        el(
          "span",
          { class: "entry-title" },
          el("span", {}, entry.title),
          (entry.badges ?? []).map((badge) =>
            el("span", { class: `pill${badge === "off" ? " tone-paused" : ""}` }, badge),
          ),
          key && drafts.has(key) ? el("span", { class: "pill tone-paused" }, "unsaved") : null,
          key && entry.exists === false ? el("span", { class: "pill" }, "not created yet") : null,
        ),
        entry.description ? el("span", { class: "entry-description" }, entry.description) : null,
      ];
      const item = key
        ? el(
            "button",
            {
              type: "button",
              class: "config-entry",
              "aria-current": current ? "true" : null,
              onclick: () => openFile(entry.source, entry.path, find),
            },
            body,
          )
        : el("div", { class: "config-entry static" }, body);
      const children = entry.children ?? [];
      const showChildren = children.length > 0 && holdsSelection(entry, selectedKey());
      return el(
        "li",
        {},
        el("div", { class: "entry-row" }, item, entry.toggle ? pluginSwitch(entry.toggle) : null),
        showChildren
          ? el("ul", { class: "config-entries config-children" }, children.map((child) => renderEntry(child)))
          : null,
      );
    }

    function pluginSwitch(toggle) {
      const box = el(
        "input",
        { type: "checkbox", checked: toggle.enabled, "aria-label": `Turn ${toggle.plugin} on for every project` },
      );
      box.addEventListener("change", async () => {
        box.disabled = true;
        try {
          await ctx.api.switchPlugin(toggle.plugin, box.checked);
          await loadListing();
        } catch (error) {
          box.checked = !box.checked;
          window.alert(error.message);
        } finally {
          box.disabled = false;
        }
      });
      return el("label", { class: "switch", title: "Sets enabledPlugins in your settings.json" }, box, "On");
    }

    async function createIn(create) {
      const name = window.prompt(`${create.label}: a name (letters, digits, dots, dashes, underscores)`);
      if (name === null) return;
      const path = newFilePath(create, name);
      if (!path) {
        window.alert("Use letters, digits, dots, dashes and underscores, starting with a letter or digit.");
        return;
      }
      try {
        const existing = await ctx.api.configFile(create.source, path);
        if (!existing.exists)
          drafts.set(fileKey(create.source, path), { content: newFileText(create.kind, name), baseHash: null });
        else window.alert("That file already exists, so it is opened instead.");
      } catch (error) {
        window.alert(error.message);
        return;
      }
      await openFile(create.source, path, "");
    }

    // Editor

    async function openFile(source, path, find) {
      state.selected = { source, path, find };
      remember();
      renderList();
      replace(pane, notice("Loading..."));
      let view;
      try {
        view = await ctx.api.configFile(source, path);
      } catch (error) {
        if (alive) replace(pane, notice(error.message, "error"));
        return;
      }
      if (!alive || selectedKey() !== fileKey(source, path)) return;
      showFile(view, find);
      if (narrow.matches) pane.scrollIntoView({ block: "start" });
    }

    function showFile(view, find) {
      const key = fileKey(view.source, view.path);
      const draft = drafts.get(key);
      // creating: a new file opened from "+ New ...", which stays a draft until
      // it is created or discarded, even while its text matches the template.
      const loaded = editorText(view.content);
      editor = {
        view,
        key,
        baseHash: draft ? draft.baseHash : view.hash,
        loaded,
        creating: Boolean(draft) && !view.exists,
      };
      const status = el("p", { class: "notice small", role: "status" });
      const conflict = el("div", { class: "config-conflict", hidden: true });
      const text = el("textarea", {
        spellcheck: "false",
        wrap: view.format === "markdown" || view.format === "text" ? "soft" : "off",
        "aria-label": `Contents of ${view.path}`,
      });
      text.value = draft ? draft.content : loaded;
      text.readOnly = !view.editable;
      const save = el("button", { type: "button", class: "primary" }, view.exists ? "Save" : "Create");
      const revert = el("button", { type: "button" }, "Discard changes");
      const remove = view.deletable ? el("button", { type: "button", class: "danger" }, "Delete") : null;

      const dirty = () => view.editable && (text.value !== editor.loaded || editor.creating);
      function refresh() {
        if (dirty()) drafts.set(key, { content: text.value, baseHash: editor.baseHash });
        else drafts.delete(key);
        save.disabled = !dirty();
        revert.hidden = !drafts.has(key);
      }

      async function store(baseHash) {
        save.disabled = true;
        status.className = "notice small";
        status.textContent = "Saving...";
        try {
          await ctx.api.saveConfigFile({ source: view.source, path: view.path, content: text.value, baseHash });
          drafts.delete(key);
          conflict.hidden = true;
          await reopen(view.exists ? "Saved." : "Created.");
        } catch (error) {
          if (error.status === 409) showConflict(error, overwrite);
          else {
            status.className = "notice small error";
            status.textContent = error.message;
          }
          save.disabled = !dirty();
        }
      }

      async function removeFile(hash) {
        try {
          await ctx.api.deleteConfigFile(view.source, view.path, hash);
          drafts.delete(key);
          state.selected = null;
          remember();
          replace(pane, notice(`Deleted ${view.path}.`, "ok"));
          loadListing();
        } catch (error) {
          if (error.status === 409) showConflict(error, deleteAnyway);
          else window.alert(error.message);
        }
      }

      // What a conflict offers besides loading the disk version: finish the save
      // or the delete against the file as it is now.
      const overwrite = {
        question: "Keep your text and overwrite the file, or load what is on disk now and lose your changes.",
        label: "Overwrite with mine",
        run: store,
      };
      const deleteAnyway = {
        question: "Delete the file as it is on disk now, or load it to see what changed.",
        label: "Delete it anyway",
        run: removeFile,
      };

      async function reopen(message) {
        const fresh = await ctx.api.configFile(view.source, view.path);
        if (!alive || selectedKey() !== key) return;
        showFile(fresh, "");
        const shown = pane.querySelector("[role=status]");
        if (shown) {
          shown.className = "notice small ok";
          shown.textContent = message;
        }
        loadListing();
      }

      function showConflict(error, choice) {
        status.className = "notice small error";
        status.textContent = error.message;
        const theirs = error.data?.hash ?? null;
        replace(
          conflict,
          el("p", { class: "small" }, choice.question),
          el(
            "div",
            { class: "row" },
            el("button", { type: "button", class: "danger", onclick: () => choice.run(theirs) }, choice.label),
            el(
              "button",
              { type: "button", onclick: () => (drafts.delete(key), reopen("Loaded the version on disk.")) },
              "Load the disk version",
            ),
          ),
        );
        conflict.hidden = false;
      }

      text.addEventListener("input", () => {
        refresh();
        const badge = list.querySelector(`[aria-current="true"] .entry-title`);
        if (badge && drafts.has(key) && !badge.querySelector(".unsaved"))
          badge.append(el("span", { class: "pill tone-paused unsaved" }, "unsaved"));
      });
      text.addEventListener("keydown", (event) => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
          event.preventDefault();
          if (dirty()) store(editor.baseHash);
        }
      });
      save.addEventListener("click", () => store(editor.baseHash));
      revert.addEventListener("click", () => {
        drafts.delete(key);
        if (!view.exists) {
          state.selected = null;
          remember();
          replace(pane, notice("Discarded. Nothing was written."));
          renderList();
          return;
        }
        text.value = editor.loaded;
        refresh();
        renderList();
      });
      remove?.addEventListener("click", () => {
        if (
          !window.confirm(
            `Delete ${view.path}? It is removed from disk; ` +
              `git history, where the folder has one, is the only way back.`,
          )
        )
          return;
        removeFile(view.hash);
      });

      const stale = draft && draft.baseHash !== view.hash && view.exists;
      replace(
        pane,
        el(
          "div",
          { class: "editor-head" },
          el("h2", {}, view.path),
          el("span", { class: "pill" }, view.format),
          view.editable ? null : el("span", { class: "pill" }, "read-only"),
        ),
        el("p", { class: "muted small editor-path" }, view.absolute),
        view.reason ? el("p", { class: "notice warn small" }, view.reason) : null,
        view.warning ? el("p", { class: "notice warn small" }, view.warning) : null,
        draft
          ? el(
              "p",
              { class: "notice warn small" },
              stale
                ? "These are your unsaved changes. " +
                  "The file changed on disk since you made them, so saving will ask what to keep."
                : "These are your unsaved changes.",
            )
          : null,
        view.exists ? null : el("p", { class: "notice small" }, "This file does not exist yet. Create writes it."),
        // The actions sit above the text so no notice can push them out of view.
        view.editable
          ? el(
              "div",
              { class: "row editor-actions" },
              save,
              revert,
              remove,
              el("span", { class: "muted small" }, "Ctrl+S saves."),
            )
          : null,
        status,
        conflict,
        text,
      );
      refresh();

      const range = findRange(text.value, find);
      if (range) {
        text.focus();
        text.setSelectionRange(range[0], range[1]);
        const line = text.value.slice(0, range[0]).split("\n").length - 1;
        const height = parseFloat(getComputedStyle(text).lineHeight) || 18;
        text.scrollTop = Math.max(0, line * height - text.clientHeight / 3);
      }
    }

    loadListing().then(() => {
      if (alive && state.selected) openFile(state.selected.source, state.selected.path, state.selected.find);
    });
    return () => {
      alive = false;
    };
  },
};
