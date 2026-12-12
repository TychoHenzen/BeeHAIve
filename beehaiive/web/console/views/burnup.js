// Burn-up of every Archon repository project: issues closed over time against
// issues opened, combined and per repository.
import { burnupSeries, dayLabel, niceTop, stacked } from "../burnup-model.js";
import { el, notice, replace } from "../dom.js";

// The server asks GitHub again after five minutes.
const POLL_MS = 300000;
const SERIES_COLORS = 8;
const SVG = "http://www.w3.org/2000/svg";

function svg(tag, attrs, parent) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  parent?.append(node);
  return node;
}

const short = (name) => name.split("/").pop();
const today = () => new Date().toISOString().slice(0, 10);

function chart(data, chosen, color, { width, height, label, readout }) {
  const { scope, done, bands } = stacked(chosen, data.length);
  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": label, class: "burnup-chart" });
  const margin = { left: 44, right: 12, top: 10, bottom: 24 };
  const inner = { w: width - margin.left - margin.right, h: height - margin.top - margin.bottom };
  const top = niceTop(scope.at(-1));
  const x = (i) => margin.left + (i / (data.length - 1)) * inner.w;
  const y = (v) => margin.top + inner.h - (v / top) * inner.h;
  for (let k = 0; k <= 4; k += 1) {
    const value = (top * k) / 4;
    svg("line", { x1: margin.left, x2: width - margin.right, y1: y(value), y2: y(value), class: "burnup-grid" }, root);
    const text = svg("text", { x: margin.left - 6, y: y(value) + 4, "text-anchor": "end" }, root);
    text.textContent = Math.round(value);
  }
  for (const [share, anchor] of [[0, "start"], [0.5, "middle"], [1, "end"]]) {
    const i = Math.round((data.length - 1) * share);
    const text = svg("text", { x: x(i), y: height - 6, "text-anchor": anchor }, root);
    text.textContent = dayLabel(data.first + i);
  }
  const along = (values) => values.map((v, i) => `${x(i)},${y(v)}`);
  for (const band of bands) {
    const points = [...along(band.top), ...along(band.bottom).reverse()];
    svg("polygon", { points: points.join(" "), class: "burnup-band", style: `fill: ${color(band.name)}` }, root);
  }
  svg("polyline", { points: along(scope).join(" "), class: "burnup-scope" }, root);
  if (!readout) return root;

  const cursor = svg("line", { y1: margin.top, y2: margin.top + inner.h, class: "burnup-cursor", visibility: "hidden" }, root);
  const show = (i) => {
    const rows = bands.map((band) => `${short(band.name)} ${band.top[i] - band.bottom[i]}`);
    readout.textContent = `${dayLabel(data.first + i)}: ${done[i]} of ${scope[i]} done. ${rows.join(", ")}`;
  };
  root.addEventListener("pointermove", (event) => {
    const box = root.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * width;
    const i = Math.min(Math.max(Math.round(((px - margin.left) / inner.w) * (data.length - 1)), 0), data.length - 1);
    cursor.setAttribute("x1", x(i));
    cursor.setAttribute("x2", x(i));
    cursor.setAttribute("visibility", "visible");
    show(i);
  });
  root.addEventListener("pointerleave", () => {
    cursor.setAttribute("visibility", "hidden");
    show(data.length - 1);
  });
  show(data.length - 1);
  return root;
}

export default {
  id: "burnup",
  title: "Burn-up",
  nav: true,
  match: (path) => (path === "/burnup" ? {} : null),
  mount(root, _params, ctx) {
    const status = el("p", { class: "muted small", role: "status" }, "Reading issues from GitHub...");
    const body = el("div");
    replace(root, el("div", { class: "page-head" }, el("h1", {}, "Burn-up"), status), body);
    const hidden = new Set();
    let repositories = [];
    let closed = false;
    let reading = false;

    function draw() {
      const data = burnupSeries(repositories, today());
      if (!data.series.length) {
        replace(body, repositories.length ? null : notice("Archon has no GitHub repository projects yet."));
        return;
      }
      // By place among all repositories, so one that cannot be read does not
      // shift the others' colors.
      const names = repositories.map((repo) => repo.name);
      const color = (name) => `var(--series-${(names.indexOf(name) % SERIES_COLORS) + 1})`;
      const chosen = data.series.filter((one) => !hidden.has(one.name));
      const readout = el("p", { class: "burnup-readout small" });
      const toggles = data.series.map(({ name }) => {
        const box = el("input", { type: "checkbox", checked: !hidden.has(name), "data-repo": name });
        box.addEventListener("change", () => {
          if (box.checked) hidden.delete(name);
          else hidden.add(name);
          draw();
        });
        return el("label", {}, box, el("span", { class: "burnup-swatch", style: `background: ${color(name)}` }), short(name));
      });
      // Redrawing replaces the checkboxes, so focus goes back to the same one.
      const focused = body.contains(document.activeElement) ? document.activeElement.dataset.repo : null;
      replace(
        body,
        el(
          "section",
          { class: "panel" },
          el("h2", {}, "All projects"),
          el("p", { class: "muted small" }, "Colored areas are closed issues. The dashed line is every issue opened."),
          el("div", { class: "burnup-legend" }, toggles),
          chart(data, chosen, color, { width: 900, height: 340, label: "Combined burn-up", readout }),
          readout,
        ),
        el(
          "div",
          { class: "burnup-grid-cards" },
          data.series.map((one) =>
            el(
              "section",
              { class: "panel" },
              el("h2", {}, short(one.name)),
              el("p", { class: "muted small" }, `${one.done.at(-1)} of ${one.scope.at(-1)} done`),
              chart(data, [one], color, { width: 420, height: 200, label: `Burn-up of ${one.name}` }),
            ),
          ),
        ),
      );
      if (focused) body.querySelector(`input[data-repo="${focused}"]`)?.focus();
    }

    async function read() {
      if (reading) return;
      reading = true;
      try {
        const answer = await ctx.api.burnup();
        if (closed) return;
        repositories = answer.repositories;
        const failed = repositories.filter((repo) => repo.error);
        status.textContent = failed.length
          ? failed
              .map((repo) => `${short(repo.name)}: ${repo.opened ? "showing an older reading" : "not shown"}. ${repo.error}`)
              .join(" ")
          : `Read from GitHub at ${new Date().toLocaleTimeString()}.`;
        draw();
      } catch (error) {
        if (!closed) status.textContent = `Could not read the burn-up: ${error.message}`;
      } finally {
        reading = false;
      }
    }

    read();
    const timer = setInterval(read, POLL_MS);
    return () => {
      closed = true;
      clearInterval(timer);
    };
  },
};
