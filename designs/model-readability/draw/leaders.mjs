// Lenses on the hall and the leaders to each inset. Every end point comes
// from layout.json and the hall geometry, so moving an inset moves its leader.
import { CLOCK, LEGEND, deskLens, group, svgDoc } from './lib.mjs';

export function leaders(data) {
  const { layout } = data;
  const sec = Object.fromEntries(layout.sections.map((s) => [s.id, s]));
  const hall = sec.hall;
  const at = (p) => ({ x: hall.x + p.x, y: hall.y + p.y });

  const deskLeader = (id, family, version, inset) => {
    const l = deskLens(family, version);
    const p = at(l);
    const midY = p.y + l.h / 2;
    const target = sec[inset];
    return group({ id, 'data-kind': 'zoom', 'data-from': `desk-${family}-${version}`, 'data-to': inset, role: 'group' },
      `<rect class="lens" x="${p.x}" y="${p.y}" width="${l.w}" height="${l.h}" rx="${l.rx}"/>` +
      `<path class="leader" d="M${p.x + l.w},${midY} L${target.x},${midY}"/>`);
  };

  const clock = at(CLOCK);
  const effort = sec['effort-inset'];
  const clockLeader = group({ id: 'leader-effort', 'data-kind': 'zoom', 'data-from': 'clock', 'data-to': 'effort-inset', role: 'group' },
    `<circle class="lens" cx="${clock.x}" cy="${clock.y}" r="${CLOCK.r + 18}"/>` +
    `<path class="leader" d="M${clock.x},${clock.y + CLOCK.r + 18} L${clock.x},${effort.y}"/>`);

  const lg = at(LEGEND);
  const gradesInset = sec['grades-inset'];
  const midY = lg.y + LEGEND.h / 2;
  const elbowX = (hall.x + 1560 + gradesInset.x) / 2;
  const legendLeader = group({ id: 'leader-grades', 'data-kind': 'zoom', 'data-from': 'legend', 'data-to': 'grades-inset', role: 'group' },
    `<rect class="lens" x="${lg.x - 12}" y="${lg.y - 10}" width="${LEGEND.w + 24}" height="${LEGEND.h + 14}" rx="22"/>` +
    `<path class="leader" d="M${lg.x + LEGEND.w + 12},${midY} L${elbowX},${midY} ` +
    `L${elbowX},${gradesInset.y + 90} L${gradesInset.x},${gradesInset.y + 90}"/>`);

  const w = layout.canvas.w, h = layout.canvas.h;
  const body = group({ id: 'leaders-all', role: 'group', 'aria-label': 'Lenses and leaders' },
    deskLeader('leader-booth', 'haiku', '5-5', 'booth-inset') +
    deskLeader('leader-rubric', 'sonnet', '5-5', 'rubric-inset') +
    clockLeader + legendLeader);
  return svgDoc(w, h, body, 'Leaders', 'Lenses on the hall, each tied to its inset.');
}
