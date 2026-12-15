// Every paused run across the install that is waiting on a person. Questions
// that offer the same choices are grouped, so one tap answers all of them.
import { attentionPanel, choiceButtons } from "../attention-panel.js";
import { ago, el, notice, replace, short } from "../dom.js";
import { questionParts, writesAnswer } from "../model.js";
import {
  failedParts,
  failedToRead,
  itemAnswerBody,
  itemKey,
  itemLines,
  itemRefusal,
  itemRun,
  itemText,
  itemWorkflow,
  questionGroups,
} from "../queue-model.js";
import { LIVE_REFRESH_MS, throttled } from "../throttle.js";

export default {
  id: "attention",
  title: "Attention",
  nav: true,
  match: (path) => (path === "/attention" ? {} : null),
  mount(root, _params, ctx) {
    const list = el("div", { class: "attention-queue" });
    replace(
      root,
      el(
        "div",
        { class: "page-head" },
        el("h1", {}, "Attention"),
        el(
          "p",
          { class: "muted" },
          "Runs paused until someone answers, and runs that failed. " +
            "Questions that offer the same choices are grouped, so one tap answers them all.",
        ),
      ),
      list,
    );

    // One card per item or group, kept across refreshes. Each item's answer
    // panel is kept on its own, by its ref, so an item that joins or leaves a
    // group keeps whatever was typed into it. A panel is rebuilt when Archon
    // revises its item or starts or stops refusing an answer to it.
    let cards = new Map();
    let panels = new Map();
    let queue = {};
    // Why each failed run failed, by its item's key, read once per revision.
    const causes = new Map();
    const said = (item) =>
      item.kind === "run_failed" ? failedParts(item, causes.get(itemKey(item))) : { text: itemText(item), more: null };
    // A failed run's panel is rebuilt when its cause arrives.
    const keyOf = (item) => `${itemKey(item, itemRefusal(queue, item))}${said(item).text}`;
    const panelOf = (item) => panels.get(keyOf(item));
    // Live events come in bursts while runs work, so they share one gate.
    const reader = throttled(() => load(), LIVE_REFRESH_MS);
    const refresh = () => (reader.soon(), ctx.refreshAttention());
    const send = (item) => (picked, text) => ctx.api.answerItem(itemAnswerBody(item, picked, text));
    const newPanel = (item) =>
      attentionPanel(
        {
          attention: item,
          text: said(item).text || itemLines(queue, item).join("\n"),
          more: said(item).more,
          send: send(item),
          runId: itemRun(item)?.id,
          refusal: itemRefusal(queue, item),
        },
        ctx,
        refresh,
      );

    async function load() {
      try {
        queue = await ctx.api.attention();
        draw();
        if (await readCauses(queue.items ?? [])) draw();
      } catch (error) {
        replace(list, notice(`Archon did not answer: ${error.message}`, "error"));
      }
    }

    // Reads the cause of each failed run that has none yet, and says whether
    // any arrived. The cards already say Archon's own line, so a read that
    // fails changes nothing and the next refresh tries again.
    async function readCauses(items) {
      const listed = new Set(items.map((item) => itemKey(item)));
      for (const key of causes.keys()) if (!listed.has(key)) causes.delete(key);
      const ids = failedToRead(items, causes);
      if (!ids.length) return false;
      const outcomes = await ctx.api.outcomes(ids).then((reply) => reply?.outcomes ?? {}, () => ({}));
      let arrived = false;
      for (const item of items) {
        const outcome = item.kind === "run_failed" ? outcomes[itemRun(item)?.id] : null;
        if (!outcome) continue;
        causes.set(itemKey(item), outcome);
        arrived = true;
      }
      return arrived;
    }

    function draw() {
      const items = queue.items ?? [];
      const degraded = queue.degraded ?? [];
      panels = new Map(items.map((item) => [keyOf(item), panelOf(item) ?? newPanel(item)]));
      const next = new Map();
      for (const group of questionGroups(items, queue)) {
        const key = JSON.stringify(group.items.map(keyOf));
        next.set(key, cards.get(key) ?? (group.items.length > 1 ? groupCard(group.items) : card(group.items[0])));
      }
      cards = next;
      replace(
        list,
        items.length ? null : notice("Nothing is waiting on you."),
        [...cards.values()],
        degraded.length ? notice(`${degraded.length} run(s) could not be read.`, "error") : null,
      );
    }

    // The run an item is about, or just its workflow when no run holds it.
    function runLink(item) {
      const run = itemRun(item);
      const name = el("strong", {}, itemWorkflow(item) ?? "run");
      return run ? el("a", { href: `#/runs/${run.id}` }, name, " ", el("code", {}, short(run.id))) : name;
    }

    function card(item) {
      return el(
        "article",
        { class: "panel" },
        el(
          "header",
          { class: "item-head" },
          runLink(item),
          el("span", { class: "muted" }, item.project?.key ?? ""),
          el("span", { class: "muted small" }, item.kind === "run_failed" ? "failed " : "paused ", ago(item.pausedAt)),
        ),
        panelOf(item),
      );
    }

    // Several runs asking the same question: the shared choices answer every
    // one of them, each with its own wording of the choice. Each run stays
    // open below for an answer of its own.
    function groupCard(items) {
      const parts = items.map((item) => questionParts(item.message));
      const agreed = parts.every((part) => part.recommended === parts[0].recommended) ? parts[0].recommended : null;
      // A choice that needs the owner's own words is answered run by run.
      const oneTap = parts[0].choices.filter((choice) => !writesAnswer(choice));
      const shared = { ...parts[0], choices: oneTap, recommended: agreed };
      // While one choice is being sent to every run, the whole card is inert:
      // a second choice, or a run's own answer, could otherwise answer some
      // runs one way and the rest another.
      let sending = false;
      const answerAll = async (picked) => {
        if (sending) throw new Error("This group is still sending an answer.");
        sending = true;
        article.inert = true;
        article.classList.add("sending");
        const failed = [];
        try {
          for (const [at, item] of items.entries()) {
            const choice = parts[at].choices.find((own) => own.key === picked.key);
            try {
              await send(item)([], choice.line);
            } catch (error) {
              failed.push(`${short(itemRun(item)?.id ?? item.ref)}: ${error.message}`);
            }
          }
        } finally {
          sending = false;
          article.inert = false;
          article.classList.remove("sending");
        }
        refresh();
        if (failed.length) throw new Error(`${failed.length} of ${items.length} answers failed:\n${failed.join("\n")}`);
      };
      const buttons = choiceButtons(shared, null, answerAll);
      const members = items.map((item, at) =>
        el(
          "li",
          {},
          el(
            "details",
            {},
            el(
              "summary",
              {},
              parts[at].headline,
              " ",
              el("span", { class: "muted small" }, "paused ", ago(item.pausedAt)),
            ),
            el("div", { class: "item-head" }, runLink(item)),
            panelOf(item),
          ),
        ),
      );
      const article = el(
        "article",
        { class: "panel attention-group" },
        el(
          "header",
          { class: "item-head" },
          el("strong", {}, `${items.length} runs ask the same question`),
          el("span", { class: "muted" }, items[0].project?.key ?? ""),
        ),
        el(
          "div",
          { class: "attention-box" },
          buttons.length ? el("p", { class: "muted small" }, `A choice below answers all ${items.length}.`) : null,
          buttons.length ? el("div", { class: "choices" }, buttons) : null,
          el("ul", { class: "attention-members" }, members),
        ),
      );
      return article;
    }

    reader.soon();
    const unsubscribe = ctx.live.subscribe(reader.soon);
    return () => {
      reader.stop();
      unsubscribe();
    };
  },
};
