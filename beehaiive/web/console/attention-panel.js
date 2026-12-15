// The controls for answering one pause, shared by the run page and the
// attention queue. An "attention" pause is answered in its declared form,
// through whatever `send` the caller gives; an "awaiting_response" pause is a
// gate resolved on its run with one of its decisions.
import { actionButton, el, notice } from "./dom.js";
import { answerReady, attentionText, expectedGate, gateDecisions, questionParts, writesAnswer } from "./model.js";

// The message as a headline anyone can read at a glance, with the rest folded
// under it. `parts` comes from questionParts.
function messageView(parts) {
  return [
    el("p", { class: "attention-headline" }, parts.headline || "Waiting for an answer."),
    parts.more
      ? el(
          "details",
          { class: "attention-more" },
          el("summary", {}, "Details"),
          el("div", { class: "attention-message" }, parts.more),
        )
      : null,
  ];
}

// One button per lettered choice. A choice that needs words of the owner's
// own focuses `text` instead of sending. `send(choice)` answers with it.
export function choiceButtons(parts, text, send, label = (choice) => `(${choice.key}) ${choice.says}`) {
  return parts.choices.map((choice) => {
    const recommended = parts.recommended === choice.key;
    const tone = `choice${recommended ? " recommended" : ""}`;
    if (writesAnswer(choice)) {
      return el("button", { type: "button", class: tone, onclick: () => text?.focus() }, label(choice));
    }
    const button = actionButton(label(choice), () => send(choice), { tone });
    if (recommended) button.append(" ", el("span", { class: "pill tone-recommended" }, "recommended"));
    return button;
  });
}

// A message-form question: its choices as buttons, and a box for any other
// answer.
function messageAnswer(attention, parts, answer, onDone) {
  const text = el(
    "textarea",
    { rows: "2", placeholder: parts.choices.length ? "Or write your own answer" : "Your answer" },
  );
  const send = async (words) => {
    await answer([], words);
    onDone();
  };
  const submit = actionButton(
    "Send answer",
    async () => {
      if (!answerReady(attention, [], text.value)) throw new Error("Write an answer first.");
      await send(text.value);
    },
    { tone: parts.choices.length ? "" : "primary" },
  );
  return el(
    "div",
    { class: "answer" },
    parts.choices.length
      ? el("div", { class: "choices" }, choiceButtons(parts, text, (choice) => send(choice.line)))
      : null,
    parts.why ? el("p", { class: "muted small" }, parts.why) : null,
    text,
    el("div", { class: "row" }, submit),
  );
}

// A select or approval form with declared options: each option is one tap,
// sent with whatever the box holds as the reason.
function pickAnswer(attention, answer, onDone) {
  const text = el("textarea", { rows: "2", placeholder: "Why (optional, sent with your pick)" });
  const buttons = attention.options.map((option) => {
    const recommended = attention.recommendation?.option === option.id;
    const button = actionButton(
      `${option.label ?? option.id}${option.does ? ` - ${option.does}` : ""}`,
      async () => {
        await answer([option.id], text.value);
        onDone();
      },
      { tone: `choice${recommended ? " recommended" : ""}` },
    );
    if (recommended) button.append(" ", el("span", { class: "pill tone-recommended" }, "recommended"));
    return button;
  });
  const why = attention.recommendation?.why
    ? el(
        "p",
        { class: "muted small" },
        `Recommendation (${attention.recommendation.confidence ?? "no"} confidence): ${attention.recommendation.why}`,
      )
    : null;
  return el("div", { class: "answer" }, el("div", { class: "choices" }, buttons), why, text);
}

// A multi_select form: tick any number, then send. Each form's boxes get a
// name of their own.
let multiForms = 0;
function multiAnswer(attention, answer, onDone) {
  const picked = new Set();
  const name = `answer-${++multiForms}`;
  const text = el("textarea", { rows: "2", placeholder: "Why (optional)" });
  const options = (attention.options ?? []).map((option) => {
    const input = el("input", {
      type: "checkbox",
      name,
      value: option.id,
      onchange: () => (input.checked ? picked.add(option.id) : picked.delete(option.id)),
    });
    const recommended = attention.recommendation?.option === option.id;
    return el(
      "label",
      { class: `option${recommended ? " recommended" : ""}` },
      input,
      el(
        "span",
        {},
        el("strong", {}, option.label ?? option.id),
        option.does ? el("span", { class: "muted" }, ` - ${option.does}`) : null,
      ),
      recommended ? el("span", { class: "pill tone-recommended" }, "recommended") : null,
    );
  });
  const submit = actionButton(
    "Send answer",
    async () => {
      const choice = [...picked];
      if (!answerReady(attention, choice, text.value)) throw new Error("Pick at least one option first.");
      await answer(choice, text.value);
      onDone();
    },
    { tone: "primary" },
  );
  return el(
    "div",
    { class: "answer" },
    el("div", { class: "options" }, options),
    text,
    el("div", { class: "row" }, submit),
  );
}

function gateAnswer(runId, approval, ctx, onDone) {
  const text = el("textarea", { rows: "3", placeholder: "Comment (optional, sent with the decision)" });
  const buttons = gateDecisions(approval).map((decision) =>
    actionButton(
      decision.label,
      async () => {
        const body = { decision: decision.id };
        if (text.value.trim()) body.text = text.value;
        const gate = expectedGate(approval);
        if (gate) body.expectedGate = gate;
        await ctx.api.respond(runId, body);
        onDone();
      },
      { tone: decision.id === "approve" ? "primary" : "" },
    ),
  );
  return el("div", { class: "answer" }, text, el("div", { class: "row" }, buttons));
}

// A failed run: Resume runs it again from its completed nodes, Abandon marks
// it cancelled, and either takes it off the queue. The questions are the run
// page's own.
function failedActions(runId, item, ctx, onDone) {
  const act = (call) => async () => {
    await call(runId);
    onDone();
  };
  return el(
    "div",
    { class: "row" },
    item.resumable
      ? actionButton("Resume", act(ctx.api.resume), {
          tone: "primary",
          confirm: "Resume this run from its completed nodes?",
        })
      : null,
    actionButton("Abandon", act(ctx.api.abandon), {
      tone: "danger",
      confirm: "Abandon this run? It is marked cancelled and its owner is stopped.",
    }),
  );
}

// One pause as the caller reads it: `attention` is the run's attention record
// or a queue item, `text` what it says (a run's record by default), `send(picked,
// text)` what answers an "attention" pause, `runId` the run a gate is resolved
// on, `approval` the run's metadata.approval when the caller has it,
// `refusal` Archon's reason for refusing an answer from here, if it gave one,
// and `more` a longer account to fold under an item that is not a question.
export function attentionPanel(
  { attention, text = attentionText(attention), send, runId, approval = null, refusal = null, more = null },
  ctx,
  onDone,
) {
  const asks = attention.kind === "attention" || attention.kind === "awaiting_response";
  const parts = asks ? questionParts(text, { lettered: attention.form === "message" }) : null;
  const box = el(
    "div",
    { class: "attention-box" },
    (parts ?? more) ? messageView(parts ?? { headline: text, more }) : el("p", { class: "attention-message" }, text),
  );
  if (refusal) {
    box.append(notice(`Archon will not take an answer to this from here: ${refusal}`, "error"));
  } else if (attention.kind === "attention") {
    if (attention.form === "message") box.append(messageAnswer(attention, parts, send, onDone));
    else if (attention.form === "multi_select") box.append(multiAnswer(attention, send, onDone));
    else if (attention.options?.length) box.append(pickAnswer(attention, send, onDone));
    else
      box.append(
        notice(
          `This ${attention.form ?? "question"} declares no options to pick from; ` +
            `answer it with archon workflow answer.`,
        ),
      );
  } else if (attention.kind === "awaiting_response") {
    if (approval) box.append(gateAnswer(runId, approval, ctx, onDone));
    else {
      const slot = el("div", {}, notice("Loading the gate's decisions..."));
      box.append(slot);
      ctx.api
        .run(runId)
        .then((detail) => slot.replaceWith(gateAnswer(runId, detail.run?.metadata?.approval ?? {}, ctx, onDone)))
        .catch((error) => slot.replaceWith(notice(error.message, "error")));
    }
  } else if (attention.kind === "run_failed" && runId) {
    box.append(failedActions(runId, attention, ctx, onDone));
  } else if (attention.kind === "stalled_tool_calls") {
    box.append(
      el(
        "ul",
        { class: "small" },
        (attention.calls ?? []).map((call) =>
          el("li", {}, `${call.name} in ${call.nodeId}, quiet for ${Math.round((call.stalledForMs ?? 0) / 1000)}s`),
        ),
      ),
    );
  }
  return box;
}
