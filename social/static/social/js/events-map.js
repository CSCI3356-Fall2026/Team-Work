import { Map, Marker, Popup, NavigationControl, setWorkerUrl } from '../vendor/maplibre/maplibre-gl.mjs';

setWorkerUrl(new URL('../vendor/maplibre/maplibre-gl-worker.mjs', import.meta.url).href);
const status = document.getElementById('campus-map-status');
const compact = document.getElementById('campus-map').classList.contains('h-campus-map-view');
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
  // Group events at a shared meeting point so overlapping pins remain usable.
  const groups = new globalThis.Map();
  const events = JSON.parse(document.getElementById('campus-map-events')?.textContent || '[]');
  for (const event of events) {
    const coordinateKey = event.coordinates.join(',');
    if (!groups.has(coordinateKey)) groups.set(coordinateKey, []);
    groups.get(coordinateKey).push(event);
  }
  for (const events of groups.values()) {
    const { location, coordinates } = events[0];
    const content = document.createElement('div');
    const heading = document.createElement('strong');
    content.append(heading);
    const slide = document.createElement('div');
    slide.setAttribute('aria-live', 'polite');
    slide.setAttribute('aria-atomic', 'true');
    content.append(slide);
    let activeIndex = 0;
    const counter = document.createElement('span');
    const showEvent = () => {
      const event = events[activeIndex];
      heading.textContent = event.location;
      const link = document.createElement('a');
      link.className = 'h-map-event-link';
      link.href = event.url;
      const title = document.createElement('strong');
      title.textContent = event.title;
      const time = document.createElement('small');
      time.textContent = `${event.starts_at} · Boston time`;
      const description = document.createElement('span');
      description.className = 'h-map-event-description';
      description.textContent = event.description;
      const action = document.createElement('span');
      action.className = 'h-map-event-action';
      action.textContent = 'View event';
      link.append(title, time);
      if (event.club_name) {
        const host = document.createElement('small');
        const label = document.createElement('strong');
        label.textContent = `Hosted by ${event.club_name}`;
        host.append(label);
        link.append(host);
      }
      link.append(description, action);
      slide.replaceChildren(link);
      counter.textContent = `${activeIndex + 1} of ${events.length}`;
    };
    if (events.length > 1) {
      const controls = document.createElement('div');
      controls.className = 'h-map-carousel-controls';
      controls.setAttribute('role', 'group');
      controls.setAttribute('aria-label', 'Events at this location');
      for (const [label, step] of [['Previous', -1], ['Next', 1]]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label;
        button.setAttribute('aria-label', `${label} event at ${location}`);
        button.addEventListener('click', () => {
          activeIndex = (activeIndex + step + events.length) % events.length;
          showEvent();
        });
        controls.append(button);
        if (step === -1) controls.append(counter);
      }
      content.append(controls);
    }
    showEvent();
    const [longitude, latitude] = coordinates;
    const directionsUrl = new URL('https://www.google.com/maps/dir/');
    directionsUrl.searchParams.set('api', '1');
    directionsUrl.searchParams.set('destination', `${latitude},${longitude}`);
    const directions = document.createElement('a');
    directions.className = 'h-map-directions-link';
    directions.href = directionsUrl.href;
    directions.target = '_blank';
    directions.rel = 'noopener noreferrer';
    directions.setAttribute('aria-label', 'Directions on Google Maps');
    const mapsLogo = document.createElement('img');
    mapsLogo.src = new URL('../img/google-maps.png', import.meta.url).href;
    mapsLogo.alt = '';
    mapsLogo.width = compact ? 28 : 44;
    mapsLogo.height = mapsLogo.width;
    directions.append(mapsLogo, 'Directions');
    content.append(directions);
    const marker = new Marker({ color: '#800020' })
      .setLngLat(coordinates)
      .setPopup(new Popup({ className: 'h-map-event-popup', maxWidth: compact ? '185px' : '260px' }).setDOMContent(content))
      .addTo(map);
    marker.getElement().setAttribute('aria-label', `${events.length} event(s) at ${location}`);
  }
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
