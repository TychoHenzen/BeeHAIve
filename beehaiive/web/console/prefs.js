// What the reader folded away, kept in this browser so it stays that way on
// the next visit: the side bar, and the Workflows page's details pane.
// ASSUMPTION: a browser that refuses storage (private mode, a full quota)
// should still fold things for this visit, so a failed read or write is
// ignored and the choice just does not last.
const PREFIX = "beehaiive.";

export function remembered(key) {
  try {
    return localStorage.getItem(PREFIX + key) === "1";
  } catch {
    return false;
  }
}

export function remember(key, on) {
  try {
    localStorage.setItem(PREFIX + key, on ? "1" : "0");
  } catch {
    // Not kept; see the note above.
  }
}

// A button that folds one part of the page away and brings it back.
// apply(hidden) shows or hides the part; labels says what the button reads
// while the part is shown and while it is hidden.
export function foldSwitch(button, key, labels, apply) {
  let hidden = remembered(key);
  const show = () => {
    button.textContent = hidden ? labels.hidden : labels.shown;
    button.setAttribute("aria-pressed", String(hidden));
    apply(hidden);
  };
  button.addEventListener("click", () => {
    hidden = !hidden;
    remember(key, hidden);
    show();
  });
  show();
  return button;
}
