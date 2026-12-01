// The Triggers page's receipts: Archon's newest trigger fires, and how each
// binding's newest fire went, which its card shows.
import { actionButton, ago, el, notice, replace } from "./dom.js";
import { fireSummary } from "./trigger-model.js";

const UNKNOWN_FIRES = "How the last fires went is unknown: ";

// Archon 0.14's `trigger list` rows: { id, sourceInstanceId, deliveryId,
// outcome, reason, receivedAt }. A row without an id still shows as raw JSON.
function receiptItem(receipt, api) {
  const id = typeof receipt?.id === "string" ? receipt.id : null;
  const detail = el("div", {});
  const inspect = async () => {
    const shown = await api.receipt(id);
    const text = shown.text ?? JSON.stringify(shown.receipt, null, 2);
    replace(detail, el("pre", { class: "json" }, text));
  };
  const source = receipt?.sourceInstanceId;
  const when = receipt?.receivedAt;
  return el(
    "li",
    {},
    el(
      "div",
      { class: "item-head" },
      el("code", {}, id ? id.slice(0, 8) : "receipt"),
      receipt?.outcome ? el("span", { class: "pill" }, receipt.outcome) : null,
      source ? el("span", {}, source) : null,
      when ? el("span", { class: "muted small" }, ago(when)) : null,
      id ? actionButton("Inspect", inspect) : null,
    ),
    receipt?.reason ? el("p", { class: "muted small" }, receipt.reason) : null,
    id ? null : el("pre", { class: "inline" }, JSON.stringify(receipt)),
    detail,
  );
}

// How a binding's newest fire went, or nothing when no receipt says.
function fireNotice(health) {
  const summary = fireSummary(health);
  if (!summary) return null;
  const when = health.receivedAt ? [" ", ago(health.receivedAt)] : null;
  const lead = summary.lead ? [summary.lead, when, ": "] : null;
  const tone = `notice ${summary.tone}`;
  return el("p", { class: tone }, lead, summary.detail);
}

// Each receipt takes Archon about a second to read, so the cards show first
// and fill in how their last fire went when that arrives. A reload meanwhile
// gives the cards new slots, and the answer is then for cards that are gone.
export async function loadHealth(page) {
  const { state, slots } = page;
  const asked = state.fireSlots;
  try {
    const { bindings } = await page.api.triggerHealth();
    if (state.fireSlots !== asked) return;
    replace(slots.healthNote);
    for (const [name, slot] of asked) {
      replace(slot, fireNotice(bindings?.[name]));
    }
  } catch (error) {
    if (state.fireSlots !== asked) return;
    replace(slots.healthNote, notice(UNKNOWN_FIRES + error.message, "error"));
  }
}

export async function loadReceipts(page) {
  const list = page.slots.receiptList;
  try {
    const { receipts } = await page.api.receipts(25);
    const rows = Array.isArray(receipts) ? receipts : [];
    const item = (receipt) => receiptItem(receipt, page.api);
    replace(
      list,
      rows.length
        ? el("ul", { class: "receipts" }, rows.map(item))
        : notice("No trigger has fired yet."),
    );
  } catch (error) {
    replace(list, notice(error.message, "error"));
  }
}
