// The central picture: the exam hall seen from above.
import {
  CLOCK, FAMILIES, HALL, LEGEND, VERSIONS, arrowHead, deskBox, deskLens, esc, fmt, group,
  lightText, lines, parseModel, pretty, r, shade, svgDoc, text,
} from './lib.mjs';

// A pen arrow from a note to the left side of a desk's lens, stopping short of it.
function arrowToLens(fromX, fromY, ctrlX, ctrlY, family, version) {
  const l = deskLens(family, version);
  const ex = l.x - 8, ey = l.y + l.h * 0.72;
  const angle = Math.atan2(ey - ctrlY, ex - ctrlX);
  return `<path class="pen" d="M${fromX},${fromY} Q${ctrlX},${ctrlY} ${r(ex)},${r(ey)}"/>` +
    `<path class="pen" d="${arrowHead(ex, ey, angle)}"/>`;
}

const PROMPT_LINES = [
  'Explain why quantum entanglement cannot be used to',
  'send a message faster than light, even though measuring',
  'one particle seems to instantly affect the other. Write',
  'for a curious adult with no physics background. Answer',
  'in plain prose paragraphs.',
];

function floor() {
  const tiles = [];
  for (let x = 90; x < HALL.w; x += 85) tiles.push(`M${x},24 L${x},${HALL.h - 16}`);
  for (let y = 105; y < HALL.h - 16; y += 85) tiles.push(`M9,${y} L${HALL.w - 9},${y}`);
  return `<rect class="floor" x="5" y="20" width="${HALL.w - 10}" height="${HALL.h - 36}"/>` +
    `<path class="tile" d="${tiles.join(' ')}"/>`;
}

function walls() {
  const b = HALL.h - 16;
  // A gap in the left wall is the door; the arc is its swing.
  return `<path class="wall" d="M5,190 L5,${b} L${HALL.w - 5},${b} L${HALL.w - 5},20 L5,20 L5,50"/>` +
    `<path class="door" d="M5,190 L125,190 M125,190 A120,120 0 0 0 5,70"/>`;
}

function cribTray() {
  const inner =
    '<title>Confiscated crib sheet</title>' +
    '<desc>Your CLAUDE.md, hooks, plugins, memory and the readability gate never reach a desk.</desc>' +
    `<rect class="table" x="150" y="44" width="210" height="206" rx="8"/>` +
    `<g transform="rotate(-5 255 147)">` +
    `<rect class="paper" x="168" y="58" width="174" height="176"/>` +
    text(182, 84, 'crib sheet', 'strong small') +
    lines(182, 106, ['your CLAUDE.md', 'hooks, plugins', 'memory', 'readability gate'], 22, 'small') +
    `</g>` +
    `<g transform="rotate(-6 255 214)">` +
    `<rect class="stamp-box" x="166" y="196" width="180" height="38" rx="4"/>` +
    text(256, 222, 'CONFISCATED', 'stamp-text', 'text-anchor="middle" style="font-size:20px"') +
    `</g>` +
    text(152, 278, 'handed in at the door', 'pen-text halo-floor', 'style="font-size:17px"') +
    text(152, 302, 'canary: 0 of 15 saw a rule', 'pen-text halo-floor', 'style="font-size:17px"');
  return group({
    id: 'crib-tray', 'data-part': 'user-instructions', 'data-scope': 'forbidden', 'data-relationship-id': 'crib-sheet-barred',
    'data-maps-to': '~/.claude/CLAUDE.md', 'data-kind': 'context', role: 'group',
    'aria-label': 'Confiscated crib sheet',
  }, inner);
}

function invigilatorTable() {
  const copies = [0, 1, 2].map((i) =>
    `<rect class="paper-shadow" x="${980 - i * 10}" y="${70 + i * 8}" width="90" height="160"/>` +
    `<rect class="paper" x="${984 - i * 10}" y="${66 + i * 8}" width="90" height="160"/>`).join('');
  const inner =
    '<title>Question paper</title>' +
    '<desc>The one fixed question, copied to every desk.</desc>' +
    `<rect class="table" x="400" y="44" width="690" height="210" rx="8"/>` +
    copies +
    `<rect class="paper" x="418" y="58" width="548" height="182"/>` +
    text(436, 84, 'QUESTION - the same on every desk', 'mono strong', 'style="font-size:15px"') +
    lines(436, 112, PROMPT_LINES, 25, '', 'style="font-size:17px"') +
    text(424, 286, "invigilator's table: one question, copied to every desk, five sittings each",
      'caption', 'style="font-size:17px"');
  return group({
    id: 'question-table', 'data-part': 'question-paper', 'data-scope': 'in', 'data-relationship-id': 'question-copied-to-desk',
    'data-maps-to': 'experiment/run_models.py#PROMPT', 'data-kind': 'input', role: 'group',
    'aria-label': 'Question paper on the invigilator table',
  }, inner);
}

function shelf(id, part, y, label, mapsTo) {
  const inner = `<title>${esc(label)}</title>` +
    `<rect class="card-out" x="1136" y="${y}" width="388" height="44" rx="3"/>` +
    `<rect class="shelf" x="1144" y="${y + 8}" width="28" height="28"/>` +
    text(1184, y + 28, label, 'shelf-label');
  return group({ id, 'data-part': part, 'data-scope': 'out', 'data-maps-to': mapsTo, role: 'group',
    'aria-label': label }, inner);
}

function cupboard() {
  const lock = `<rect class="lock" x="1488" y="48" width="26" height="22" rx="3"/>` +
    `<path class="axis" d="M1493,48 L1493,40 Q1501,30 1509,40 L1509,48"/>`;
  return `<g id="cupboard" role="group" aria-label="Locked cupboard: not in this sitting" data-kind="container">` +
    `<rect class="cupboard" x="1124" y="34" width="412" height="270" rx="6"/>` + lock +
    text(1140, 64, 'LOCKED CUPBOARD', 'mono strong', 'style="font-size:16px"') +
    text(1316, 64, 'not in this sitting', 'pen-text', 'style="font-size:16px"') +
    shelf('shelf-ngram', 'measures-not-run', 82, 'n-gram measures, round-trip baseline',
      'https://arxiv.org/html/2610.29162v1') +
    shelf('shelf-judge', 'quality-judge', 136, 'quality judge (only a gist check ran)',
      'experiment/score.py#main') +
    shelf('shelf-mythos', 'mythos', 190, 'Mythos (verified organisations only)',
      'claude-api skill: model overview') +
    shelf('shelf-archon', 'archon-question', 244, 'the Archon question (not chosen)', 'user request') +
    `</g>`;
}

function signs() {
  const cols = VERSIONS.map((v, i) =>
    text(HALL.gridX + i * HALL.colW + 85, HALL.gridY - 6, v.replace('-', '.'), 'col-sign',
      'text-anchor="middle"')).join('');
  const rows = FAMILIES.map((f, i) =>
    text(20, HALL.gridY + i * HALL.rowH + 96, f[0].toUpperCase() + f.slice(1), 'row-sign')).join('');
  return `<g id="signs">${cols}${rows}</g>`;
}

function desk(cell, rank) {
  const b = deskBox(cell.family, cell.version);
  const light = lightText(cell.score);
  const id = `desk-${cell.family}-${cell.version}`;
  const inner =
    `<title>${esc(pretty(cell.model))}: difficulty ${fmt(cell.score)}, rank ${rank} of 15</title>` +
    `<path class="partition" d="M${b.x + 10},${b.y + 168} L${b.x + 10},${b.y + 12} ` +
    `L${b.x + 160},${b.y + 12} L${b.x + 160},${b.y + 168}"/>` +
    `<rect class="desk" x="${b.x + 20}" y="${b.y + 20}" width="130" height="120" rx="4"/>` +
    `<rect class="sheet" x="${b.x + 33}" y="${b.y + 28}" width="104" height="96" ` +
    `style="fill:${shade(cell.score)}"/>` +
    text(b.x + 85, b.y + 84, fmt(cell.score), `score${light ? ' light' : ''}`,
      'text-anchor="middle" style="font-size:30px"') +
    text(b.x + 85, b.y + 112, `#${rank}`, `rank${light ? ' light' : ''}`, 'text-anchor="middle"') +
    text(b.x + 85, b.y + 164, pretty(cell.model), 'desk-label', 'text-anchor="middle"');
  return group({ id, 'data-part-id': 'sealed-desk', 'data-scope': 'in', 'data-model': cell.model,
    'data-score': cell.score.toFixed(2), 'data-rank': rank, role: 'group',
    'aria-label': `${pretty(cell.model)} desk` }, inner);
}

function emptySlot(family, version) {
  const b = deskBox(family, version);
  return `<rect class="empty-slot" x="${b.x + 20}" y="${b.y + 20}" width="130" height="120" rx="4"/>`;
}

function grid(cells) {
  const ranked = [...cells].sort((a, b) => a.score - b.score);
  const rank = new Map(ranked.map((c, i) => [c.model, i + 1]));
  const seated = new Set(cells.map((c) => `${c.family}|${c.version}`));
  const empties = FAMILIES.flatMap((f) => VERSIONS.filter((v) => !seated.has(`${f}|${v}`))
    .map((v) => emptySlot(f, v))).join('');
  const desks = cells.map((c) => desk(c, rank.get(c.model))).join('');
  return group({
    id: 'desks', 'data-part': 'model-roster', 'data-scope': 'in', 'data-relationship-id': 'roster-seats-desks',
    'data-maps-to': 'experiment/runs/baseline/', 'data-kind': 'population', role: 'group',
    'aria-label': 'Seating plan: fifteen models',
  }, '<title>Seating plan</title><desc>Families are rows, versions are columns. ' +
    'Each sheet shows its difficulty score; darker is harder.</desc>' + empties + desks);
}

function penNotes() {
  const fable45 = deskBox('fable', '4-5');
  const opus45 = deskBox('opus', '4-5');
  const easy = text(fable45.x + 8, fable45.y + 60, 'easiest three:', 'pen-text halo-floor',
    'style="font-size:20px"') +
    text(fable45.x + 8, fable45.y + 88, 'the whole 4.5', 'pen-text halo-floor', 'style="font-size:20px"') +
    text(fable45.x + 8, fable45.y + 116, 'column', 'pen-text halo-floor', 'style="font-size:20px"') +
    `<path class="pen" d="M${fable45.x + 120},${fable45.y + 30} Q${fable45.x + 130},${fable45.y} ` +
    `${opus45.x + 112},${opus45.y + 176}"/>` +
    `<path class="pen" d="${arrowHead(opus45.x + 112, opus45.y + 176, -Math.PI / 2 - 0.2)}"/>`;

  const s51 = deskBox('opus', '5-1');
  const opus5 = deskBox('opus', '5');
  const nx = s51.x + 14, ny = s51.y + 58;
  const hard = text(nx, ny, 'hardest three:', 'pen-text halo-floor', 'style="font-size:20px"') +
    text(nx, ny + 28, '#13 Haiku 5.5, #14 Opus 5,', 'pen-text halo-floor', 'style="font-size:18px"') +
    text(nx, ny + 54, '#15 Sonnet 5.5', 'pen-text halo-floor', 'style="font-size:18px"') +
    `<path class="pen" d="M${nx - 6},${ny - 8} L${opus5.x + 158},${opus5.y + 66}"/>` +
    `<path class="pen" d="${arrowHead(opus5.x + 158, opus5.y + 66, Math.PI + 0.1)}"/>` +
    arrowToLens(nx + 262, ny - 24, nx + 286, ny - 90, 'sonnet', '5-5') +
    arrowToLens(nx + 190, ny - 26, nx + 216, ny - 230, 'haiku', '5-5');
  return `<g id="pen-notes">${easy}${hard}</g>`;
}

function notePassing() {
  const a = deskBox('haiku', '4-6');
  const cx = a.x + 250, cy = a.y + 70;
  const plane = `<path class="axis" d="M${cx - 50},${cy + 10} L${cx + 46},${cy - 18} L${cx - 22},${cy + 30} Z ` +
    `M${cx + 46},${cy - 18} L${cx - 14},${cy + 6} L${cx - 22},${cy + 30}"/>` +
    `<path class="door" d="M${a.x - 6},${cy + 14} Q${cx - 120},${cy - 30} ${cx - 56},${cy + 6}"/>`;
  const cross = `<path class="pen" d="M${cx - 50},${cy - 34} L${cx + 50},${cy + 46} M${cx + 50},${cy - 34} L${cx - 50},${cy + 46}"/>`;
  const inner = '<title>No notes between desks</title>' +
    '<desc>Each answer ran in its own process and folder; no answer could see another.</desc>' +
    plane + cross +
    text(a.x + 40, a.y + 150, 'no notes between desks: each answer ran alone', 'pen-text halo-floor',
      'style="font-size:18px"');
  return group({ id: 'note-passing', 'data-part': 'note-passing', 'data-scope': 'forbidden',
    'data-from': 'sealed-desk', 'data-to': 'sealed-desk', 'data-relationship-id': 'no-notes-between-desks', 'data-kind': 'link', role: 'group',
    'aria-label': 'No notes between desks' }, inner);
}

function clock() {
  const { x, y, r: rad } = CLOCK;
  const ticks = Array.from({ length: 12 }, (_, i) => {
    const a = (i / 12) * Math.PI * 2;
    return `M${r(x + Math.cos(a) * (rad - 8))},${r(y + Math.sin(a) * (rad - 8))} ` +
      `L${r(x + Math.cos(a) * (rad - 2))},${r(y + Math.sin(a) * (rad - 2))}`;
  }).join(' ');
  const inner = '<title>Clock: extra time stands for the effort setting</title>' +
    `<circle class="clock-face" cx="${x}" cy="${y}" r="${rad}"/>` +
    `<path class="axis" d="${ticks}"/>` +
    `<path class="clock-hand" d="M${x},${y} L${x},${y - 28} M${x},${y} L${x + 20},${y + 8}"/>` +
    text(x + 78, y - 6, 'clock: extra time', 'caption', 'style="font-size:18px"') +
    text(x + 78, y + 20, 'stands for effort', 'caption', 'style="font-size:18px"');
  return group({ id: 'clock', 'data-part-id': 'extra-time', 'data-scope': 'in', role: 'group', 'aria-label': 'Clock: extra time stands for effort' }, inner);
}

function legend() {
  const { x, y } = LEGEND;
  const steps = [-1.2, -0.8, -0.4, 0, 0.4, 0.8, 1.2];
  const sw = steps.map((s, i) =>
    `<rect class="sheet" x="${x + 60 + i * 58}" y="${y + 30}" width="58" height="30" style="fill:${shade(s)}"/>`).join('');
  const tick = (s, label) => text(x + 60 + (steps.indexOf(s) + 0.5) * 58, y + 82, label, 'small',
    'text-anchor="middle"');
  const inner = '<title>Difficulty score</title>' +
    '<desc>Mean of six z-scores against the fifteen-model average. Zero is the average model; lower is easier.</desc>' +
    text(x, y + 20, 'sheet shade and number = difficulty score', 'small strong') +
    sw + tick(-0.8, '-0.8') + tick(0, '0 = average') + tick(0.8, '+0.8') +
    text(x, y + 52, 'easier', 'small') + text(x + 470, y + 52, 'harder', 'small');
  return group({ id: 'legend', 'data-part': 'difficulty-score', 'data-scope': 'in',
    'data-maps-to': 'experiment/score.py#main', 'data-kind': 'metric', 'data-epistemic': 'proposed', 'data-relationship-id': 'score-shades-desk',
    role: 'group', 'aria-label': 'Difficulty score legend' }, inner);
}

export function hall(data) {
  const cells = Object.values(data.all.cells).filter((c) => c.baseline)
    .map((c) => ({ ...parseModel(c.model), model: c.model, score: c.composite }));
  const body = floor() + walls() + signs() + grid(cells) + cribTray() + invigilatorTable() +
    cupboard() + penNotes() + notePassing() + clock() + legend() +
    text(20, HALL.h - 66, 'dashed outline: no model', 'small') +
    text(20, HALL.h - 44, 'at that version', 'small');
  return svgDoc(HALL.w, HALL.h, body, 'Exam hall',
    'Fifteen Claude models at sealed desks answer one question; darker sheets are harder to read.');
}
