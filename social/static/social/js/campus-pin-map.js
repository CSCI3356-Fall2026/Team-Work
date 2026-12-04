import { Map, NavigationControl, setWorkerUrl } from '../vendor/maplibre/maplibre-gl.mjs';

setWorkerUrl(new URL('../vendor/maplibre/maplibre-gl-worker.mjs', import.meta.url).href);

export const CAMPUS_MAP_CENTER = [-71.1685, 42.3355];

export function createCampusPinMap(container, bounds, center = CAMPUS_MAP_CENTER) {
  const map = new Map({
    container,
    style: 'https://tiles.openfreemap.org/styles/liberty',
    center,
    zoom: 16,
    maxBounds: bounds,
  });
  map.addControl(new NavigationControl());
  return map;
}
