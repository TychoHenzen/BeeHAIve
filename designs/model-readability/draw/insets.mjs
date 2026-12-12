// Level 1 insets with words: inside one booth, and what the red pen marks.
import { esc, group, lines, svgDoc, text } from './lib.mjs';

function keptOut(x, y, label, wallX, side) {
  const tip = side === 'left' ? wallX - 12 : wallX + 12;
  const start = side === 'left' ? x + 270 : x - 4;
  const dir = side === 'left' ? 1 : -1;
  return `<rect class="card-out" x="${x}" y="${y}" width="266" height="46" rx="4"/>` +
    text(x + 14, y + 29, label, 'small') +
    `<path class="pen-thin" d="M${x + 10},${y + 24} L${x + 14 + label.length * 7.6},${y + 22}"/>` +
    `<path class="pen-thin" d="M${start},${y + 23} L${tip},${y + 23} M${tip + dir * 4},${y + 10} L${tip + dir * 4},${y + 36}"/>`;
}

export function booth() {
  const W = 1140, H = 470;
  const rules = group({ id: 'booth-rules', 'data-part': 'harness-leftover', 'data-scope': 'in', 'data-relationship-id': 'rules-in-every-booth',
    'data-maps-to': 'experiment/runs/canary/*.json', 'data-kind': 'constraint', role: 'group',
    'aria-label': 'Rules taped in every booth' },
  '<title>Rules taped in every booth</title>' +
    '<desc>Context no flag could remove; identical for every model.</desc>' +
    `<rect class="notice" x="396" y="274" width="370" height="146" rx="3"/>` +
    text(410, 298, 'taped in every booth, cannot be removed:', 'small strong') +
    lines(410, 322, ['Agent SDK identity line', 'your account email, date, platform',
      'identical text for all 15 models', '2 of 15 quoted the email note back'], 22, 'small') +
    text(410, 410, '--bare would drop it, but needs an API key', 'tiny mono'));

  const inside =
    `<path class="partition" style="stroke-width:9" d="M360,446 L360,118 L800,118 L800,446"/>` +
    `<rect class="desk" x="380" y="136" width="400" height="290" rx="6"/>` +
    `<rect class="paper" x="396" y="152" width="222" height="108"/>` +
    text(410, 180, 'the question', 'strong', 'style="font-size:18px"') +
    lines(410, 206, ['identical for all 15 models', 'five sittings each'], 23, 'small') +
    `<rect class="paper" x="630" y="152" width="136" height="108"/>` +
    text(642, 178, 'system prompt', 'small strong') +
    lines(642, 202, ['"You are a', 'helpful', 'assistant."'], 20, 'small') +
    rules;

  const left = ['your CLAUDE.md and rules', 'hooks and plugins', 'memory, past sessions',
    'tools and MCP servers'].map((l, i) => keptOut(30, 132 + i * 64, l, 360, 'left')).join('');
  const leftCaption = lines(30, 410, ['claude -p in an empty folder: no settings,',
    'no tools, no MCP, no saved session'], 20, 'tiny mono');

  const right = keptOut(844, 132, 'other models\' answers', 800, 'right') +
    `<rect class="card" x="844" y="206" width="266" height="214" rx="4"/>` +
    text(858, 234, 'canary check', 'strong', 'style="font-size:18px"') +
    lines(858, 260, ['each model was asked to quote', 'any rule it had about dashes', 'or final messages'], 22, 'small') +
    text(858, 380, '15 of 15: none', 'pen-text', 'style="font-size:26px"');

  const body = `<rect class="frame" x="0" y="0" width="${W}" height="${H}" rx="14"/>` +
    text(30, 50, 'Inside one booth', 'inset-title') +
    text(30, 84, 'What every model saw, and what stayed outside the walls.', 'caption') +
    group({ id: 'sealed-desk', 'data-part': 'sealed-desk', 'data-scope': 'in',
      'data-maps-to': 'experiment/run_models.py#run_one', 'data-kind': 'actor', role: 'group',
      'aria-label': 'Sealed desk' },
    '<title>Sealed desk</title>' +
      '<desc>One isolated claude -p process per answer.</desc>' + inside) +
    group({ id: 'kept-out', 'data-part-id': 'user-instructions', 'data-scope': 'forbidden', 'data-relationship-id': 'crib-sheet-barred', role: 'group',
      'aria-label': 'Kept outside the booth' }, left + leftCaption + right);
  return svgDoc(W, H, body, 'Inside one booth', 'What each model saw and what was kept out.');
}

const ROWS = [
  { key: 'orc_overt', name: "Object relative, with 'that'", parts: ['a coin flip ', ["that even she can't rig"]] },
  { key: 'orc_reduced', name: "Object relative, 'that' left out", parts: ['the result ', ['you get']] },
  { key: 'stacked', name: 'Three or more nouns in a row', parts: ['by ', ['fiber optic cable']] },
  { key: 'deplen', name: 'Long links between words',
    parts: ['the statistical ', ['outcomes'], ' your partner ', ['sees'], ' on their particle'],
    note: 'how far a word sits from the word it hangs on; long sentences count more' },
  { key: 'denominal', name: 'Noun used as a verb', parts: ['nature ', ['hands'], ' them a coin flip'],
    note: 'approximate: a WordNet guess, not the paper\'s classifier', pen: true },
  { key: 'inanimate', name: "A thing doing a person's verb", parts: [['Experiments confirm'], ' this correlation'],
    note: 'approximate: a WordNet guess, not the paper\'s classifier', pen: true },
];

function phrase(x, y, parts) {
  const spans = parts.map((p) => (Array.isArray(p)
    ? `<tspan class="marked">${esc(p[0])}</tspan>` : `<tspan>${esc(p)}</tspan>`)).join('');
  return `<text x="${x}" y="${y}" style="font-size:22px">${spans}</text>`;
}

export function rubric(data) {
  const W = 1140, H = 680;
  const mu = data.all.mu;
  const rows = ROWS.map((row, i) => {
    const y = 114 + i * 74;
    const avg = row.key === 'deplen'
      ? `15-model average: ${mu.deplen.toFixed(1)} words per link`
      : `15-model average: ${mu[row.key].toFixed(1)} per 1,000 words`;
    const note = row.note ? text(470, y + 32, row.note, row.pen ? 'pen-text' : 'tiny',
      row.pen ? 'style="font-size:15px"' : '') : '';
    return group({ id: `mark-${row.key}`, 'data-relationship-id': 'pen-marks-answers', role: 'group', 'aria-label': row.name },
      `<path class="pen-thin" d="M30,${y + 2} l10,-8"/>` +
      text(48, y + 4, String(i + 1), 'pen-text', 'style="font-size:18px"') +
      text(70, y + 4, row.name, 'strong', 'style="font-size:19px"') +
      text(70, y + 30, avg, 'tiny') +
      phrase(470, y + 6, row.parts) + note);
  }).join('');
  const sep = '<path class="axis" d="M30,566 L1110,566"/>';
  const footer =
    text(30, 598, 'Grade = the six rates averaged, each scaled against the 15-model mean.', '', 'style="font-size:19px"') +
    text(30, 626, 'The single grade is this page\'s summary; the paper reports each measure on its own.', 'pen-text', 'style="font-size:17px"') +
    text(30, 656, 'Not marked: rare word pairs and trigram surprise (no reference corpus, see the locked cupboard).', 'tiny');
  const body = `<rect class="frame" x="0" y="0" width="${W}" height="${H}" rx="14"/>` +
    text(30, 50, 'What the red pen marks', 'inset-title') +
    text(30, 82, 'Six constructions the paper links to harder reading. Example phrases are from the answers.', 'caption') +
    group({ id: 'rubric', 'data-part': 'red-pen-rubric', 'data-scope': 'in',
      'data-maps-to': 'experiment/score.py#score_response', 'data-kind': 'measure',
      'data-epistemic': 'inferred', role: 'group', 'aria-label': 'Red-pen rubric' },
    '<title>Red-pen rubric</title><desc>The six measures counted in each answer.</desc>' + rows + sep + group({ id: 'rubric-to-grade', 'data-relationship-id': 'marks-make-score', role: 'group', 'aria-label': 'How the six marks make one grade' }, footer));
  return svgDoc(W, H, body, 'What the red pen marks', 'The six measures from the paper, with examples.');
}
