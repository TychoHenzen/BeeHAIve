// What changed between two versions of a file, line by line, for the
// Workflows page's editor: each line both versions share, each line only the
// old one has, and each line only the new one has, grouped into hunks with a
// few lines around each change.

// Above this many line pairs between the first and last change, the lines in
// between are shown as removed and added whole, so a pasted-over file cannot
// stall the page.
const MOST_PAIRS = 4_000_000;
const AROUND = 3;

// The longest run of lines a and b share, as {kind, text} entries in order.
function shared(a, b) {
  const width = b.length + 1;
  const longest = new Uint32Array((a.length + 1) * width);
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      longest[i * width + j] =
        a[i] === b[j]
          ? longest[(i + 1) * width + j + 1] + 1
          : Math.max(longest[(i + 1) * width + j], longest[i * width + j + 1]);
    }
  }
  const out = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      out.push({ kind: "same", text: a[i] });
      i += 1;
      j += 1;
    } else if (longest[(i + 1) * width + j] >= longest[i * width + j + 1]) {
      out.push({ kind: "gone", text: a[i] });
      i += 1;
    } else {
      out.push({ kind: "added", text: b[j] });
      j += 1;
    }
  }
  return [...out, ...a.slice(i).map((text) => ({ kind: "gone", text })), ...b.slice(j).map(added)];
}

const same = (text) => ({ kind: "same", text });
const added = (text) => ({ kind: "added", text });

// Every line of before and after as {kind: "same" | "gone" | "added", text,
// old, new}, where old and new are its 1-based line numbers, or null on the
// side that lacks it. Line endings do not count as a change.
export function lineDiff(before, after) {
  const a = before.replace(/\r\n/g, "\n").split("\n");
  const b = after.replace(/\r\n/g, "\n").split("\n");
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start += 1;
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA -= 1;
    endB -= 1;
  }
  const midA = a.slice(start, endA);
  const midB = b.slice(start, endB);
  const middle =
    midA.length * midB.length > MOST_PAIRS
      ? [...midA.map((text) => ({ kind: "gone", text })), ...midB.map(added)]
      : shared(midA, midB);
  const lines = [...a.slice(0, start).map(same), ...middle, ...a.slice(endA).map(same)];
  let old = 0;
  let now = 0;
  return lines.map((line) => {
    if (line.kind !== "added") old += 1;
    if (line.kind !== "gone") now += 1;
    return { ...line, old: line.kind === "added" ? null : old, new: line.kind === "gone" ? null : now };
  });
}

// The changed lines with up to `around` unchanged lines on each side, as
// hunks of {old, new, lines}: where the hunk starts on each side, then its
// lines. Two changes close enough to share context share a hunk.
export function hunks(diff, around = AROUND) {
  const keep = new Set();
  diff.forEach((line, at) => {
    if (line.kind === "same") return;
    for (let k = Math.max(0, at - around); k <= Math.min(diff.length - 1, at + around); k += 1) keep.add(k);
  });
  const out = [];
  let open = null;
  diff.forEach((line, at) => {
    if (!keep.has(at)) {
      open = null;
      return;
    }
    if (!open) {
      open = { old: line.old ?? firstAfter(diff, at, "old"), new: line.new ?? firstAfter(diff, at, "new"), lines: [] };
      out.push(open);
    }
    open.lines.push(line);
  });
  return out;
}

// The line number on one side where a hunk that opens with the other side's
// line begins: the next line that side has, or one past its last.
function firstAfter(diff, at, side) {
  for (let k = at; k < diff.length; k += 1) if (diff[k][side] !== null) return diff[k][side];
  for (let k = at - 1; k >= 0; k -= 1) if (diff[k][side] !== null) return diff[k][side] + 1;
  return 1;
}

// How many lines the draft adds and removes.
export function changeCount(diff) {
  return {
    added: diff.filter((line) => line.kind === "added").length,
    gone: diff.filter((line) => line.kind === "gone").length,
  };
}
