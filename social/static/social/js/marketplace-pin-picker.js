import { Marker } from '../vendor/maplibre/maplibre-gl.mjs';
import { CAMPUS_MAP_CENTER, createCampusPinMap } from './campus-pin-map.js';

const form = document.getElementById('reply-form');
const { body, latitude, longitude } = form.elements;
const dialog = document.getElementById('meetup-pin-dialog');
const title = document.getElementById('meetup-pin-title');
const status = document.getElementById('meetup-pin-status');
const openButton = document.getElementById('meetup-pin-open');
const removeAction = document.getElementById('meetup-pin-remove-action');
const attachment = document.getElementById('meetup-pin-attachment');
const centerButton = document.getElementById('meetup-pin-center');
const confirm = document.getElementById('meetup-pin-confirm');
const pickerActions = document.getElementById('meetup-pin-picker-actions');
const viewerActions = document.getElementById('meetup-pin-viewer-actions');
const directions = document.getElementById('meetup-pin-directions');
const bounds = JSON.parse(document.getElementById('meetup-pin-bounds').textContent);
const [[west, south], [east, north]] = bounds;
const pickerPrompt = 'Click or tap the map to drop a pin, or move the map and use its center.';
let map;
let marker;
let pendingPin;
let picking = false;

function readPin(lng, lat) {
  if (!lng.trim() || !lat.trim()) return null;
  const point = [Number(lng), Number(lat)];
  return point[0] >= west && point[0] <= east && point[1] >= south && point[1] <= north ? point : null;
}

function showPin(point) {
  if (point) {
    if (!marker) marker = new Marker({ color: '#800020' });
    marker.setLngLat(point).addTo(map);
    marker.getElement().setAttribute('aria-label', 'Meetup spot');
  } else {
    marker?.remove();
  }
}

function selectPoint({ lng, lat }) {
  pendingPin = [lng, lat];
  showPin(pendingPin);
  confirm.disabled = false;
  status.textContent = 'Pin placed. Select another spot to move it.';
}

function showMap(point, link = null) {
  picking = link === null;
  pendingPin = picking ? point : null;
  pickerActions.hidden = !picking;
  viewerActions.hidden = picking;
  title.textContent = picking ? 'Choose a meetup spot' : 'Meetup spot';
  status.textContent = picking ? pickerPrompt : 'Pinned spot on the campus map.';
  dialog.classList.toggle('h-meetup-preview', !picking);
  confirm.disabled = !pendingPin;
  if (link) directions.href = link.href;
  dialog.showModal();

  try {
    const center = point || CAMPUS_MAP_CENTER;
    if (map) {
      map.resize();
      map.jumpTo({ center, zoom: 16 });
    } else {
      map = createCampusPinMap('meetup-pin-map', bounds, center);
      map.on('click', ({ lngLat }) => {
        if (picking) selectPoint(lngLat);
      });
      map.on('load', () => { centerButton.disabled = false; });
      map.on('error', () => {
        if (centerButton.disabled) status.textContent = 'Map data could not load. Check your connection and reopen the map.';
      });
    }
    showPin(point);
  } catch {
    status.textContent = 'The campus map could not open.';
  }
}

function updateAttachment(point) {
  longitude.value = point ? point[0].toFixed(6) : '';
  latitude.value = point ? point[1].toFixed(6) : '';
  body.required = !point;
  attachment.textContent = point ? 'Meetup pin attached.' : '';
  attachment.hidden = !point;
  removeAction.hidden = !point;
  openButton.textContent = point ? 'Change pin' : 'Add meetup pin';
}

openButton.addEventListener('click', () => showMap(readPin(longitude.value, latitude.value)));
centerButton.addEventListener('click', () => selectPoint(map.getCenter()));
confirm.addEventListener('click', () => {
  updateAttachment(pendingPin);
  dialog.close();
});
document.getElementById('meetup-pin-remove').addEventListener('click', () => {
  updateAttachment(null);
  openButton.focus();
});

for (const link of document.querySelectorAll('.h-meetup-pin')) {
  link.addEventListener('click', (event) => {
    const point = readPin(link.dataset.longitude, link.dataset.latitude);
    if (!point || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    showMap(point, link);
  });
}

updateAttachment(readPin(longitude.value, latitude.value));
document.getElementById('meetup-pin-actions').hidden = false;
