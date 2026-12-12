// The Burn-up page's arithmetic: running totals by day from the dates each
// repository's issues were opened and closed.

const DAY_MS = 86400000;

export const dayNumber = (date) => Math.floor(Date.parse(date) / DAY_MS);
export const dayLabel = (number) => new Date(number * DAY_MS).toISOString().slice(0, 10);

function running(dates, first, length) {
  const totals = new Array(length).fill(0);
  for (const date of dates) {
    const index = Math.min(Math.max(dayNumber(date) - first, 0), length - 1);
    totals[index] += 1;
  }
  for (let i = 1; i < length; i += 1) totals[i] += totals[i - 1];
  return totals;
}

// repositories: [{ name, opened, closed }], today: a "YYYY-MM-DD" date.
// Returns the first day and, per repository, its scope and done totals on each
// day up to today. A repository with no reading (opened is null) is left out.
export function burnupSeries(repositories, today) {
  const read = repositories.filter((repo) => Array.isArray(repo.opened));
  const last = dayNumber(today);
  let first = last;
  for (const repo of read) for (const date of repo.opened) first = Math.min(first, dayNumber(date));
  // Two days at least, so a chart has a width to draw across.
  first = Math.min(first, last - 1);
  const length = last - first + 1;
  const series = read.map((repo) => ({
    name: repo.name,
    scope: running(repo.opened, first, length),
    done: running(repo.closed, first, length),
  }));
  return { first, length, series };
}

// The chosen repositories added together: the scope line, the done total, and
// each one's done band as [bottom, top] by day.
export function stacked(series, length) {
  const scope = new Array(length).fill(0);
  let top = new Array(length).fill(0);
  const bands = series.map((one) => {
    const bottom = top;
    top = bottom.map((value, i) => value + one.done[i]);
    one.scope.forEach((value, i) => (scope[i] += value));
    return { name: one.name, bottom, top };
  });
  return { scope, done: top, bands };
}

// A round number at or above `value`, for the top of the y axis.
export function niceTop(value) {
  if (value <= 4) return 4;
  const step = 10 ** Math.floor(Math.log10(value));
  return Math.ceil(value / step) * step;
}
