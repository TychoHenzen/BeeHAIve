// How often a page may read again. Every read a page starts on its own, on a
// live event or on a timer, goes through `throttled`, so a busy Archon gets
// one request of a kind at a time from a page, however many events arrive.
// Archon's server answers one request at a time and each costs it a pass over
// its database, so requests that overlap only make every page slower.
// No DOM here, so node --test covers it (tests/console-overview-reader.test.mjs).

// ASSUMPTION: a page may show a change up to five seconds after Archon
// reports it. A read a person asks for (a button, a filter) is not delayed.
export const LIVE_REFRESH_MS = 5000;

// Runs `read` at most once every `everyMs`, and never while a read is still
// under way, however often `soon` is called. A call to `soon` inside the wait
// runs once the wait ends. A call while a read is going runs one more read
// after it ends, again no sooner than `everyMs` after the last one started,
// so the page never ends on a reading older than the last event. After `stop`
// nothing runs. `read` handles its own errors, because nothing waits on the
// timer that starts it.
export function throttled(read, everyMs, clock = Date.now) {
  let last = -Infinity;
  let timer = null;
  let reading = false;
  let again = false;
  let stopped = false;
  function schedule() {
    timer = setTimeout(run, Math.max(0, last + everyMs - clock()));
  }
  async function run() {
    timer = null;
    if (stopped) return;
    reading = true;
    last = clock();
    try {
      await read();
    } finally {
      reading = false;
      if (again && !stopped) schedule();
      again = false;
    }
  }
  return {
    soon() {
      if (stopped) return;
      if (reading) again = true;
      else if (timer === null) schedule();
    },
    stop() {
      stopped = true;
      clearTimeout(timer);
      timer = null;
    },
  };
}
