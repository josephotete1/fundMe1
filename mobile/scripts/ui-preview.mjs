import { readdir, mkdir, copyFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';
import Jimp from 'jimp-compact';

const root = fileURLToPath(new URL('../../', import.meta.url));
const results = join(root, 'mobile/test-results');
const directory = (await readdir(results)).find((name) => name.startsWith('fundme-reference-screens-'));
if (!directory) throw new Error('Run the browser tests before generating the UI preview.');
// Arrange the screenshots in the order the user sees the recharge flow.
const screens = [
  '01-welcome.png', '02-sign-in.png', '03-home.png', '04-recharge.png',
  '05-review.png', '06-processing.png', '07-success.png', '08-history.png',
];
const width = 258;
const height = Math.round(844 * width / 390);
const gap = 24;
const rowHeight = height;
const canvas = new Jimp(width * 4 + gap * 5, rowHeight * 2 + gap * 3, '#E4EFF8');
// Scale each captured screen and place it in its row and column on the preview image.
for (const [index, file] of screens.entries()) {
  const shot = await Jimp.read(join(results, directory, file));
  shot.resize(width, height);
  const x = gap + (index % 4) * (width + gap);
  const y = gap + Math.floor(index / 4) * (rowHeight + gap);
  canvas.composite(shot, x, y);
}
await mkdir(join(root, 'docs'), { recursive: true });
await canvas.writeAsync(join(root, 'docs/ui-preview.png'));
console.log('Saved docs/ui-preview.png from the browser screenshots.');
const desktop = (await readdir(results)).find((name) => name.startsWith('fundme-desktop-uses-the-sc-'));
if (desktop) {
  await copyFile(join(results, desktop, 'desktop-home.png'), join(root, 'docs/desktop-preview.png'));
  console.log('Saved docs/desktop-preview.png from the desktop browser screenshot.');
}
