// Where each step of a flowchart sits and which arrows join the steps. Pure,
// so node --test covers every rule (tests/console-flow-layout.test.mjs).
//
// Each item is one step of a scope (a run's top level or one loop round):
//   id      the step's id in the scope
//   name    what the reader sees
//   deps    the ids its definition depends on, or null when no definition
//           was found
//   drawn   whether the step ran, so it gets a card
//   order   when it started, so a row reads left to right in time
//   branch  for a step skipped because its own condition was false, that
//           condition; null otherwise
//
// A skipped step gets no card. An arrow passes through it to the nearest
// step that ran, and arrows a longer path already implies are left out, so
// a step that waits on twenty earlier steps shows only the last one.

// The steps that ran which each drawn step waited on, through skipped ones.
function parentsOf(drawn, byId) {
  const reached = new Map();
  function through(id, seen) {
    const item = byId.get(id);
    // ASSUMPTION: a dependency on a step this scope never reached (a running
    // round, or a definition changed since the run) has nothing to draw.
    if (!item) return [];
    if (item.drawn) return [id];
    if (reached.has(id)) return reached.get(id);
    if (seen.has(id)) return [];
    seen.add(id);
    const found = [...new Set((item.deps ?? []).flatMap((dep) => through(dep, seen)))];
    reached.set(id, found);
    return found;
  }
  const parents = new Map();
  drawn.forEach((item, index) => {
    // With no definition, the step follows the one that started before it.
    const found =
      item.deps === null
        ? drawn.slice(index - 1, index).map((d) => d.id)
        : item.deps.flatMap((dep) => through(dep, new Set()));
    parents.set(item.id, [...new Set(found)].filter((id) => id !== item.id));
  });
  return parents;
}

// One arrow per parent, unless another parent already comes after it.
function shortestEdges(drawn, parents) {
  const ancestors = new Map();
  function above(id) {
    if (ancestors.has(id)) return ancestors.get(id);
    const all = new Set();
    ancestors.set(id, all);
    for (const parent of parents.get(id) ?? []) {
      all.add(parent);
      for (const older of above(parent)) all.add(older);
    }
    return all;
  }
  return drawn.flatMap((item) => {
    const own = parents.get(item.id);
    return own
      .filter((parent) => !own.some((other) => other !== parent && above(other).has(parent)))
      .map((parent) => ({ from: parent, to: item.id }));
  });
}

// A step's row is one past the deepest step it waited on.
function ranksOf(drawn, parents) {
  const rank = new Map();
  function rankOf(id) {
    if (rank.has(id)) return rank.get(id);
    rank.set(id, 0);
    const value = Math.max(-1, ...(parents.get(id) ?? []).map(rankOf)) + 1;
    rank.set(id, value);
    return value;
  }
  for (const item of drawn) rankOf(item.id);
  return rank;
}

// A branch not taken sits beside the latest step it waited on that ran, in
// that step's row. Steps skipped only because an earlier branch was not
// taken, or an earlier step failed, are counted.
function notTaken(items, byId, rank) {
  const branches = new Map();
  let hidden = 0;
  for (const item of items.filter((i) => !i.drawn)) {
    const from = typeof item.branch === "string" ? (item.deps ?? []).filter((dep) => byId.get(dep)?.drawn) : [];
    if (!from.length) {
      hidden += 1;
      continue;
    }
    const parent = from.reduce((a, b) => (rank.get(b) > rank.get(a) ? b : a));
    const labels = branches.get(parent) ?? new Map();
    labels.set(item.branch, [...(labels.get(item.branch) ?? []), item.name]);
    branches.set(parent, labels);
  }
  const stubs = [...branches].map(([parent, labels]) => ({
    parent,
    rank: rank.get(parent),
    branches: [...labels].map(([when, names]) => ({ when, names })),
  }));
  return { stubs, hidden };
}

export function layoutFlow(items) {
  const byId = new Map(items.map((item) => [item.id, item]));
  const drawn = items.filter((item) => item.drawn).sort((a, b) => a.order - b.order);
  const parents = parentsOf(drawn, byId);
  const rank = ranksOf(drawn, parents);
  return { rank, edges: shortestEdges(drawn, parents), ...notTaken(items, byId, rank) };
}
