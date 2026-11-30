import { LngLat, Map, Marker, NavigationControl, setWorkerUrl } from '../vendor/maplibre/maplibre-gl.mjs';

setWorkerUrl(new URL('../vendor/maplibre/maplibre-gl-worker.mjs', import.meta.url).href);

const form = document.getElementById('event-form');
const location = form.elements.location;
const name = form.elements.custom_location_name;
const latitude = form.elements.latitude;
const longitude = form.elements.longitude;
const dialog = document.getElementById('event-pin-dialog');
const status = document.getElementById('event-pin-status');
const centerButton = document.getElementById('event-pin-center');
const confirm = document.getElementById('event-pin-confirm');
const { bounds, presetLocations, minDistance, reservedNames } = JSON.parse(
  document.getElementById('event-pin-settings').textContent,
);
const normalizeName = (value) => value.trim().replace(/\s+/g, ' ').toLowerCase();
const reserved = new Set(reservedNames.map(normalizeName));
const presets = Object.entries(presetLocations).map(([label, coordinates]) => [label, LngLat.convert(coordinates)]);
let map;
let marker;
let pin;
let confirmed = false;

function placePin(point) {
  const candidate = new LngLat(Number(point.lng.toFixed(6)), Number(point.lat.toFixed(6)));
  const nearby = presets.find(([, coordinates]) => candidate.distanceTo(coordinates) < minDistance);
  if (nearby) {
    status.textContent = `Choose a pin at least ${minDistance} meters from ${nearby[0]}, or select it from the dropdown.`;
    return;
  }
  pin = candidate;
  if (!marker) marker = new Marker({ color: '#800020', draggable: false });
  marker.setLngLat(pin).addTo(map);
  confirm.disabled = false;
  status.textContent = 'Pin placed. Click another spot to move it.';
}

function openPicker() {
  dialog.showModal();
  if (map) {
    map.resize();
    return;
  }

  try {
    const existingPin = latitude.value && longitude.value
      ? [Number(longitude.value), Number(latitude.value)]
      : null;
    map = new Map({
      container: 'event-pin-map',
      style: 'https://tiles.openfreemap.org/styles/liberty',
      center: existingPin || [-71.1685, 42.3355],
      zoom: 16,
      maxBounds: bounds,
    });
    map.addControl(new NavigationControl());
    map.on('click', (event) => placePin(event.lngLat));
    map.on('load', () => {
      centerButton.disabled = false;
      if (existingPin && !pin) {
        placePin({ lng: existingPin[0], lat: existingPin[1] });
      }
    });
    map.on('error', () => {
      if (centerButton.disabled) status.textContent = 'Map data could not load. Check your connection and try again.';
    });
  } catch {
    status.textContent = 'The map could not open. Go back to choose a preset location.';
  }
}

form.addEventListener('submit', (event) => {
  if (location.value === 'custom' && !confirmed) {
    event.preventDefault();
    if (!dialog.open) openPicker();
  }
});

centerButton.addEventListener('click', () => placePin(map.getCenter()));
document.getElementById('event-pin-cancel').addEventListener('click', () => dialog.close());
confirm.addEventListener('click', () => {
  if (!name.value.trim()) {
    status.textContent = 'Enter a name for the meeting point.';
    name.focus();
    return;
  }
  if (reserved.has(normalizeName(name.value))) {
    status.textContent = 'Choose a different name. This name is reserved for the location dropdown.';
    name.focus();
    return;
  }
  longitude.value = pin.lng.toFixed(6);
  latitude.value = pin.lat.toFixed(6);
  dialog.close();
  confirmed = true;
  form.requestSubmit();
  confirmed = false;
});
