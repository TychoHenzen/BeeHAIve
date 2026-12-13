// Level 1 charts: extra time (effort) and how sure the grades are.
import { fmt, group, pretty, r, shade, svgDoc, text } from './lib.mjs';

const LEVELS = ['low', 'medium', 'high', 'xhigh', 'max'];
const SHORT = { low: 'low', medium: 'medium', high: 'high', xhigh: 'xhigh', max: 'max' };
const PANELS = [
  ['claude-opus-4-5', 'claude-opus-4-7', 'claude-sonnet-4-6'],
  ['claude-haiku-5-5', 'claude-opus-5', 'claude-sonnet-5-5'],
];

const tok = (n) => (n >= 10000 ? `${(n / 1000).toFixed(1)}k tok` : `${Math.round(n).toLocaleString('en-US')} tok`);

function baselineRanks(cells) {
  const base = Object.values(cells).filter((c) => c.baseline).sort((a, b) => a.composite - b.composite);
  return new Map(base.map((c, i) => [c.model, i + 1]));
}

function panel(model, px, py, cells, rank) {
  const pw = 485, ph = 280;
  const yOf = (s) => py + 44 + (3 - s) * 26;
  const cxOf = (i) => px + 76 + i * 86;
  const parts = [`<rect class="card" x="${px}" y="${py}" width="${pw}" height="${ph}" rx="8"/>`,
    `<rect class="band" x="${cxOf(1) - 41}" y="${py + 38}" width="82" height="${ph - 46}"/>`,
    text(px + 14, py + 28, pretty(model), 'strong', 'style="font-size:20px"'),
    text(px + 14 + pretty(model).length * 11 + 8, py + 28, `#${rank} of 15`, 'tiny'),
    `<path class="zero" d="M${px + 36},${r(yOf(0))} L${px + pw - 12},${r(yOf(0))}"/>`];
  [-1, 0, 1, 2].forEach((s) => parts.push(text(px + 30, yOf(s) + 5, s === 0 ? '0' : fmt(s).replace('.00', ''),
    'tiny', 'text-anchor="end"')));
  LEVELS.forEach((lvl, i) => {
    const cx = cxOf(i);
    const c = cells[`${model}|${lvl}`];
    parts.push(text(cx, py + 256, SHORT[lvl], 'small', 'text-anchor="middle"'));
    if (!c) {
      parts.push(text(cx, yOf(0) - 12, 'n/a', 'tiny muted', 'text-anchor="middle"'));
      return;
    }
    const h = (c.words_mean / 1000) * 52;
    parts.push(`<rect class="bar" x="${cx - 22}" y="${r(py + 236 - h)}" width="44" height="${r(h)}"/>`,
      text(cx, py + 232 - h, String(Math.round(c.words_mean)), 'tiny', 'text-anchor="middle"'),
      `<path class="whisker" d="M${cx},${r(yOf(c.ci95[0]))} L${cx},${r(yOf(c.ci95[1]))}"/>`,
      `<circle class="dot" cx="${cx}" cy="${r(yOf(c.composite))}" r="8" style="fill:${shade(c.composite)}"/>`,
      text(cx, py + 274, tok(c.out_tokens_mean), 'tiny', 'text-anchor="middle"'));
  });
  return group({ id: `effort-${model.replace('claude-', '')}`, role: 'group',
    'aria-label': `${pretty(model)} by effort` }, parts.join(''));
}

export function effort(data) {
  const W = 1560, H = 730;
  const cells = data.all.cells;
  const ranks = baselineRanks(cells);
  const panels = PANELS.flatMap((row, ri) => row.map((m, ci) =>
    panel(m, 30 + ci * 505, 118 + ri * 296, cells, ranks.get(m)))).join('');
  const haikuLow = cells['claude-haiku-5-5|low'], haikuMax = cells['claude-haiku-5-5|max'];
  const ratio = Math.round(haikuMax.out_tokens_mean / haikuLow.out_tokens_mean);
  const words = (haikuMax.words_mean / haikuLow.words_mean).toFixed(1);
  const body = `<rect class="frame" x="0" y="0" width="${W}" height="${H}" rx="14"/>` +
    text(30, 50, 'Extra time: what effort buys', 'inset-title') +
    text(30, 84, 'Five answers per setting. Dot: grade with 95% whiskers. Bar: words. Below: output tokens.', 'caption') +
    text(1000, 46, 'more time buys longer answers,', 'pen-text', 'style="font-size:21px"') +
    text(1000, 76, 'not easier ones', 'pen-text', 'style="font-size:21px"') +
    text(1000, 104, `Haiku 5.5 at max: ${ratio}x the tokens of low, ${words}x the words`, 'pen-text', 'style="font-size:15px"') +
    group({ id: 'effort-panels', 'data-part': 'extra-time', 'data-scope': 'in', 'data-relationship-id': 'extra-time-varies-desk',
      'data-maps-to': 'experiment/runs/effort/', 'data-kind': 'variable', role: 'group',
      'aria-label': 'Extra time: effort sweep' },
    '<title>Extra time</title><desc>Grade, words and output tokens at every effort level for six models.</desc>' +
      panels) +
    text(30, 714, 'Top row: easy end. Bottom row: hard end. Shaded column: medium, the baseline. n/a: level not offered. ' +
      'Haiku 4.5 and Sonnet 4.5 have no effort setting, so Opus 4.7 and Sonnet 4.6 stand in.', 'tiny');
  return svgDoc(W, H, body, 'Extra time', 'What each effort level changes for six models.');
}

export function grades(data) {
  const W = 1140, H = 664;
  const cells = Object.values(data.all.cells).filter((c) => c.baseline)
    .sort((a, b) => a.composite - b.composite);
  const rob = data.robustness;
  const xOf = (s) => 230 + (s + 2) * 120;
  const yOf = (i) => 166 + i * 28;
  const grid = [-2, -1, 0, 1, 2, 3].map((s) =>
    `<path class="${s === 0 ? 'zero' : 'tile'}" d="M${xOf(s)},150 L${xOf(s)},${yOf(14) + 16}"/>` +
    text(xOf(s), yOf(14) + 42, s === 0 ? '0' : fmt(s).replace('.00', ''), 'small', 'text-anchor="middle"')).join('');
  const rows = cells.map((c, i) => {
    const y = yOf(i);
    const easy = rob.easiest_counts[c.model];
    const hard = rob.hardest_counts[c.model];
    const tag = easy ? `${easy} of ${rob.variants} easiest` : hard ? `${hard} of ${rob.variants} hardest` : '';
    return group({ id: `grade-${c.model.replace('claude-', '')}`, role: 'group',
      'aria-label': `${pretty(c.model)} ${fmt(c.composite)}` },
    text(206, y + 6, pretty(c.model), '', 'text-anchor="end" style="font-size:17px"') +
      `<path class="whisker" d="M${r(xOf(c.ci95[0]))},${y} L${r(xOf(c.ci95[1]))},${y}"/>` +
      `<circle class="dot" cx="${r(xOf(c.composite))}" cy="${y}" r="8" style="fill:${shade(c.composite)}"/>` +
      (tag ? text(880, y + 5, tag, (easy || hard) === rob.variants ? 'small strong' : 'small') : ''));
  }).join('');
  const body = `<rect class="frame" x="0" y="0" width="${W}" height="${H}" rx="14"/>` +
    text(30, 50, 'How sure the grades are', 'inset-title') +
    text(30, 84, 'Baseline answers. Whiskers: 95% interval from resampling answers, then sentences.', 'caption') +
    text(880, 122, 'in the end three when', 'tiny strong') +
    text(880, 140, 'one measure is dropped', 'tiny strong') +
    group({ id: 'grade-chart', 'data-part': 'grade-certainty', 'data-scope': 'in', 'data-relationship-id': 'certainty-bounds-score',
      'data-maps-to': 'experiment/robustness.py', 'data-kind': 'uncertainty', role: 'group',
      'aria-label': 'How sure the grades are' },
    '<title>How sure the grades are</title><desc>Each model with its 95% interval, easiest at the top.</desc>' +
      grid + rows) +
    text(640, 196, 'only the ends', 'pen-text', 'style="font-size:19px"') +
    text(640, 222, 'separate', 'pen-text', 'style="font-size:19px"') +
    text(xOf(-2) - 26, yOf(14) + 42, 'easier', 'small', 'text-anchor="end"') +
    text(xOf(3) + 18, yOf(14) + 42, 'harder', 'small') +
    text(30, H - 14, 'Opus 5.5 reads easier than Opus 5, the same direction the paper reports.', 'tiny');
  return svgDoc(W, H, body, 'How sure the grades are', 'Difficulty scores with 95% intervals.');
}
