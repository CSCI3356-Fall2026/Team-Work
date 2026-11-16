import { copyFile, mkdir } from 'node:fs/promises';
const destination = new URL('../social/static/social/vendor/maplibre/', import.meta.url);
await mkdir(destination, { recursive: true });
for (const file of ['maplibre-gl.mjs', 'maplibre-gl-worker.mjs', 'maplibre-gl-shared.mjs', 'maplibre-gl.css']) {
  await copyFile(new URL(`../node_modules/maplibre-gl/dist/${file}`, import.meta.url), new URL(file, destination));
}
await copyFile(new URL('../node_modules/maplibre-gl/LICENSE.txt', import.meta.url), new URL('LICENSE.txt', destination));
