// How the Overview page reads the last day of runs from Archon. The dashboard
// lists runs newest first, a page at a time, and the outcomes endpoint says
// what each finished run did. The api comes in as an argument, so node --test
// drives every rule here with a fake (tests/console-overview-reader.test.mjs).
import { DAY_MS, MOST_PAGES, PAGE_SIZE, reachedStart } from "./overview-model.js";
import { batches } from "./run-outcomes.js";

const never = () => false;

// Every run on the pages that reach back to the day before nowMs, and whether
// they reached that far. Paging stops at the first page that reaches back
// past the window, or after MOST_PAGES pages, when `complete` is false.
// `stopped` says the reader left the page, so no further page is asked for.
export async function readDay(api, nowMs, { stopped = never } = {}) {
  const runs = [];
  for (let page = 0; page < MOST_PAGES; page += 1) {
    if (stopped()) return { runs, complete: false };
    const reply = await api.runs({ limit: PAGE_SIZE, offset: runs.length });
    const rows = reply?.runs ?? [];
    runs.push(...rows);
    if (reachedStart(rows, nowMs - DAY_MS)) return { runs, complete: true };
  }
  return { runs, complete: false };
}

// Reads what the runs `ids` names did into `outcomes`, a batch the endpoint
// accepts at a time. onBatch runs after each batch, so the page can draw what
// it has while the rest are read. Once `stopped` says the reader left the
// page, no further batch is asked for.
export async function readOutcomes(api, ids, outcomes, { onBatch = () => {}, stopped = never } = {}) {
  for (const batch of batches(ids)) {
    if (stopped()) return;
    const reply = await api.outcomes(batch);
    Object.assign(outcomes, reply?.outcomes ?? {});
    onBatch();
  }
}

// Runs `read` at most once every `everyMs`, and never while a read is still
// under way, however often `soon` is called. A call to `soon` inside the wait
// runs once the wait ends; when a read is still going by then, it is dropped,
// and the next call to `soon` asks again. After `stop` nothing runs. `read`
// handles its own errors, because nothing waits on the timer that starts it.
export function throttled(read, everyMs, clock = Date.now) {
  let last = -Infinity;
  let timer = null;
  let reading = false;
  let stopped = false;
  async function run() {
    timer = null;
    if (reading || stopped) return;
    reading = true;
    last = clock();
    try {
      await read();
    } finally {
      reading = false;
    }
  }
  return {
    soon() {
      if (timer !== null || stopped) return;
      timer = setTimeout(run, Math.max(0, last + everyMs - clock()));
    },
    stop() {
      stopped = true;
      clearTimeout(timer);
      timer = null;
    },
  };
}
