// Shared helpers for this design only: data loading, the hall grid, the
// difficulty wash, and a few hand-drawn shapes.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

export function loadData() {
  const read = (p) => JSON.parse(fs.readFileSync(path.join(ROOT, p), 'utf8'));
  const all = read('experiment/results/all.json');
  const robustness = read('experiment/results/robustness.json');
  const layout = read('layout.json');
  return { all, robustness, layout };
}

export const esc = (s) => String(s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

export function text(x, y, s, cls = '', extra = '') {
  return `<text x="${r(x)}" y="${r(y)}"${cls ? ` class="${cls}"` : ''}${extra ? ` ${extra}` : ''}>${esc(s)}</text>`;
}

// Several lines of text, one baseline per line.
export function lines(x, y, list, step, cls = '', extra = '') {
  return list.map((s, i) => text(x, y + i * step, s, cls, extra)).join('');
}

export const r = (n) => Math.round(n * 10) / 10;

export function svgDoc(w, h, inner, title, desc) {
  const meta = (title ? `<title>${esc(title)}</title>` : '') + (desc ? `<desc>${esc(desc)}</desc>` : '');
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}">${meta}\n${inner}\n</svg>\n`;
}

export function group(attrs, inner) {
  const a = Object.entries(attrs).filter(([, v]) => v !== undefined && v !== null)
    .map(([k, v]) => `${k}="${esc(v)}"`).join(' ');
  return `<g ${a}>${inner}</g>`;
}

// Hall grid: families are rows, versions are columns.
export const FAMILIES = ['haiku', 'sonnet', 'opus', 'fable'];
export const VERSIONS = ['4-5', '4-6', '4-7', '4-8', '5', '5-1', '5-2', '5-5'];
export const HALL = { w: 1560, h: 1240, gridX: 150, gridY: 350, colW: 170, rowH: 190 };

export function deskBox(family, version) {
  const fi = FAMILIES.indexOf(family);
  const vi = VERSIONS.indexOf(version);
  return { x: HALL.gridX + vi * HALL.colW, y: HALL.gridY + fi * HALL.rowH, w: HALL.colW, h: HALL.rowH };
}

// The lens drawn over a desk: a rounded box around the booth walls and the
// name, so it never crosses the column sign above or the label below.
export function deskLens(family, version) {
  const b = deskBox(family, version);
  return { x: b.x + 2, y: b.y + 4, w: 166, h: 172, rx: 22 };
}

// Fixed points in the hall that leaders aim at.
export const CLOCK = { x: 640, y: 1160, r: 40 };
export const LEGEND = { x: 980, y: 1118, w: 520, h: 96 };

export function parseModel(id) {
  const m = id.replace('claude-', '').match(/^([a-z]+)-(.+)$/);
  return { family: m[1], version: m[2] };
}

export function pretty(id) {
  const { family, version } = parseModel(id);
  return `${family[0].toUpperCase()}${family.slice(1)} ${version.replace('-', '.')}`;
}

export const fmt = (s) => (s > 0.005 ? '+' : '') + s.toFixed(2).replace('-0.00', '0.00');

// Blue-black ink wash: pale for easy prose, dark for hard prose.
const PALE = [238, 242, 247];
const DARK = [36, 52, 79];
export function shadeT(score) {
  return Math.min(1, Math.max(0, (score + 1.2) / 2.5));
}
export function shade(score) {
  const t = shadeT(score);
  const c = PALE.map((p, i) => Math.round(p + (DARK[i] - p) * t));
  return `rgb(${c.join(',')})`;
}
export const lightText = (score) => shadeT(score) > 0.55;

// A hand-drawn loop around a box, a little overshoot at the start.
export function loop(x, y, w, h, pad = 10) {
  const x0 = x - pad, y0 = y - pad, x1 = x + w + pad, y1 = y + h + pad, k = 26;
  return `M${r(x0 + k)},${r(y0 - 3)} L${r(x1 - k)},${r(y0)} Q${r(x1)},${r(y0)} ${r(x1 + 2)},${r(y0 + k)} ` +
    `L${r(x1)},${r(y1 - k)} Q${r(x1)},${r(y1)} ${r(x1 - k)},${r(y1 + 2)} L${r(x0 + k)},${r(y1)} ` +
    `Q${r(x0)},${r(y1)} ${r(x0 - 2)},${r(y1 - k)} L${r(x0)},${r(y0 + k)} Q${r(x0)},${r(y0 - 4)} ${r(x0 + k + 30)},${r(y0 - 6)}`;
}

export function arrowHead(x, y, angle, size = 12) {
  const a1 = angle + Math.PI * 0.82, a2 = angle - Math.PI * 0.82;
  return `M${r(x + size * Math.cos(a1))},${r(y + size * Math.sin(a1))} L${r(x)},${r(y)} ` +
    `L${r(x + size * Math.cos(a2))},${r(y + size * Math.sin(a2))}`;
}
