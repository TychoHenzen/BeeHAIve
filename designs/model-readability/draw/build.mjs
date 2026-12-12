// Writes every section SVG from the scored results. Run from anywhere:
//   node designs/model-readability/draw/build.mjs
import fs from 'node:fs';
import path from 'node:path';
import { ROOT, loadData } from './lib.mjs';
import { hall } from './hall.mjs';
import { booth, rubric } from './insets.mjs';
import { effort, grades } from './charts.mjs';
import { leaders } from './leaders.mjs';

const data = loadData();
const out = path.join(ROOT, 'sections');
fs.mkdirSync(out, { recursive: true });
const files = {
  'hall.svg': hall(data),
  'booth.svg': booth(data),
  'rubric.svg': rubric(data),
  'effort.svg': effort(data),
  'grades.svg': grades(data),
  'leaders.svg': leaders(data),
};
for (const [name, svg] of Object.entries(files)) {
  if (/[^\x00-\x7f]/.test(svg)) throw new Error(`${name} has non-ASCII characters`);
  fs.writeFileSync(path.join(out, name), svg, 'utf8');
}
console.log(`wrote ${Object.keys(files).length} sections to ${out}`);
