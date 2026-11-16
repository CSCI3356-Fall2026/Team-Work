import { Map, NavigationControl, setWorkerUrl } from '../vendor/maplibre/maplibre-gl.mjs';

setWorkerUrl(new URL('../vendor/maplibre/maplibre-gl-worker.mjs', import.meta.url).href);
const status = document.getElementById('campus-map-status');
const campusView = { center: [-71.1685, 42.3355], zoom: 16, pitch: 60, bearing: -25 };

try {
  const map = new Map({
    container: 'campus-map',
    style: 'https://tiles.openfreemap.org/styles/liberty',
    ...campusView,
    cooperativeGestures: true,
    maxPitch: 75,
    minZoom: 15.5,
    maxZoom: 19,
    // Include Chestnut Hill campus and Cleveland Circle to the east.
    maxBounds: [[-71.181, 42.326], [-71.14, 42.347]],
  });
  map.addControl(new NavigationControl({ visualizePitch: true }), 'top-right');
  map.on('error', () => {
    status.textContent = 'Some map data could not load. Check your connection or reload the page.';
  });
  map.on('load', () => {
    // OpenFreeMap uses the OpenMapTiles building layer and height attributes.
    const layers = map.getStyle().layers;
    if (!layers.some((layer) => layer.type === 'fill-extrusion')) {
      const building = layers.find((layer) => layer['source-layer'] === 'building');
      if (building) {
        const labels = layers.find((layer) => layer.type === 'symbol' && layer.layout?.['text-field']);
        map.addLayer({
          id: 'campus-3d-buildings',
          type: 'fill-extrusion',
          source: building.source,
          'source-layer': 'building',
          minzoom: 14,
          paint: {
            'fill-extrusion-color': '#c8b7a6',
            'fill-extrusion-height': ['coalesce', ['get', 'render_height'], 6],
            'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0],
            'fill-extrusion-opacity': 0.85,
          },
        }, labels?.id);
      }
    }
    status.textContent = 'Explore the Chestnut Hill campus. Hold Ctrl (⌘ on Mac) while scrolling to zoom.';
  });
} catch (error) {
  status.textContent = 'The 3D map is unavailable. Try a browser with WebGL enabled.';
}
