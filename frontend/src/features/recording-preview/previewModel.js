// Standalone preview draft; embedded AnyHUD uses the validated recording layout.
import { createRecordingDraft, normalizeRecordingDraft, previewSettings } from './recordingDraft.js';
import { projectHudPlacement, REFERENCE_HEIGHT } from './previewViewport.js';
export const STORAGE_KEY = 'insight.recording-visual-preview.v2';
export const DEFAULT_SETTINGS = previewSettings(createRecordingDraft());
// CS2 2000952 native panel anchors measured at 1920x1080. Sizes use the
// 1680x945 preview plane; saved legacy Y uses the historical 1050 travel plane.
export const ITEMS = {
  radar: { nameKey: 'record.preview.element.radar', x: 0, y: 0, w: 262.5, h: 248.5 },
  topbar: { nameKey: 'record.preview.element.topbar', x: 549.5, y: 3.5, w: 581, h: 154 },
  killfeed: { nameKey: 'record.preview.element.killfeed', x: 1270, y: 95, w: 414.75, h: 152.25 },
  money: { nameKey: 'record.preview.element.money', x: 0, y: 980, w: 178.5, h: 70 },
  health: { nameKey: 'record.preview.element.health', x: 535.5, y: 971.333333, w: 101.5, h: 63 },
  ammo: { nameKey: 'record.preview.element.ammo', x: 1043, y: 971.333333, w: 115.5, h: 63 },
  weapons: { nameKey: 'record.preview.element.weapons', x: 1412.25, y: 688.4554973821989, w: 267.75, h: 276.5 },
  bottomDecoration: { nameKey: 'record.preview.element.bottomDecoration', x: 651, y: 871.5, w: 378, h: 178.5 },
  identity: { nameKey: 'record.preview.element.identity', x: 812, y: 974, w: 56, h: 56 },
  chat: { nameKey: 'record.preview.element.chat', x: 10, y: 805, w: 440, h: 80 },
  // Radio is one event type in the shared POV message stack, not a movable panel.
  radio: { nameKey: 'record.preview.element.radio', x: 10, y: 768, w: 440, h: 26, visibilityOnly: true },
  voice: { nameKey: 'record.preview.element.voice', x: 12, y: 900, w: 360, h: 58 },
  input: { nameKey: 'record.preview.element.input', x: 679.4375, y: 783.4592696629213, w: 321.125, h: 166.25 },
  scoreboard: { nameKey: 'record.preview.scoreboard', x: 420, y: 256.375, w: 840, h: 537.25 },
};
export const INPUT_POSITIONS = {
  bottom_center: { x: 679.4375, y: 783.4592696629213 },
  minimap_below: { x: 4, y: 521 },
  weapon_right: { x: 1358, y: 521 },
};
export const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
export function getItem(id, settings = DEFAULT_SETTINGS) {
  const item = ITEMS[id];
  if (settings.pov) return item;
  if (id === 'radar') return { ...item, x: 4, y: 4, w: 240, h: 280 };
  if (id === 'topbar') return { ...item, h: 166.25 };
  // Native HudSpecplayer__Bg is spec-width (460) × 72 at 1080p.
  if (id === 'identity') return { ...item, x:638.75, y:971.333333, w:402.5, h:63 };
  return item;
}
export function normalizePlacement(id, placement = {}, settings = DEFAULT_SETTINGS) {
  const item = getItem(id, settings);
  const scale = clamp(Number.isFinite(placement.scale) ? placement.scale : 1, 0.5, 1.75);
  return {
    x: clamp(Number.isFinite(placement.x) ? placement.x : item.x, 0, 1680 - item.w * scale),
    y: clamp(Number.isFinite(placement.y) ? placement.y : item.y, 0, 1050 - item.h * scale),
    scale, hidden: placement.hidden === true,
  };
}
export function getDefaultPlacement(id, settings, viewport) {
  const p = normalizePlacement(id, id === 'input' ? INPUT_POSITIONS[settings.inputPosition] : {}, settings);
  // Native health/ammo sit at fixed offsets from the screen centre. Mapping
  // each default independently through travel fractions pulls them into the
  // centre decoration at 4:3/16:10. Explicit user placements still use travel.
  if (viewport && ['health', 'ammo'].includes(id)) {
    const item = getItem(id, settings);
    const x = Math.max(0, Math.min(viewport.width - item.w, item.x + (viewport.width - 1680) / 2));
    p.x = x * (1680 - item.w) / Math.max(1, viewport.width - item.w);
  }
  if (viewport && id === 'input' && settings.inputPosition === 'weapon_right') {
    const weapons=getItem('weapons',settings), input=getItem('input',settings);
    const weaponTop=weapons.y*(viewport.height-weapons.h)/(1050-weapons.h);
    const targetY=Math.max(0,weaponTop-input.h-14);
    p.y=targetY*(1050-input.h)/Math.max(1,viewport.height-input.h);
  }
  return p;
}
export function getPlacement(id, settings, layout, viewport) {
  if (settings.anyhud && layout[id] && !layout[id].defaultPosition) return normalizePlacement(id, layout[id], settings);
  return { ...getDefaultPlacement(id, settings, viewport), hidden: settings.anyhud && layout[id]?.hidden === true };
}
export function isVisible(id, settings, layout, events) {
  if (settings[id] === false || (id !== 'identity' && !settings[id])) return false;
  if (id === 'scoreboard' && !events.scoreboard) return false;
  if (id === 'killfeed' && events.kills === 0) return false;
  return !(settings.anyhud && layout[id]?.hidden);
}
export function readDraft(raw) {
  const fresh = { recording: createRecordingDraft(), anyhud: false, layout: {} };
  try {
    const data = JSON.parse(raw);
    if (data?.version !== 2 || !data.recording || !data.layout) return fresh;
    fresh.recording = normalizeRecordingDraft(data.recording);
    fresh.anyhud = data.anyhud === true;
    for (const id of Object.keys(ITEMS)) if (data.layout[id] && typeof data.layout[id] === 'object') fresh.layout[id] = normalizePlacement(id, data.layout[id], previewSettings(fresh.recording, fresh.anyhud));
    return fresh;
  } catch { return fresh; }
}

// Project once for painting, measuring and overlap checks, including transient
// visibility and the native lift above the Demo playback controls.
export function projectPreviewItems(ids, settings, layout, events, viewport) {
  return ids.map(id => {
    const item = getItem(id, settings);
    const p = getPlacement(id, settings, layout, viewport);
    const projected = projectHudPlacement(item, p, viewport);
    // The last radio line moves down when the two sample chat rows are absent.
    if (id === 'radio' && !isVisible('chat', settings, layout, events)) projected.y += 2 * 23.25;
    const aboveControls = ['money', 'health', 'ammo', 'weapons', 'identity', 'bottomDecoration', 'chat', 'radio', 'voice'].includes(id)
      || (id === 'input' && ['bottom_center', 'weapon_right'].includes(settings.inputPosition));
    if (settings.demoPlayback && aboveControls && !(settings.anyhud && layout[id] && !layout[id].defaultPosition)) {
      projected.y = Math.max(0, projected.y - 86);
    }
    const visible = isVisible(id, settings, layout, events);
    return { id, item, p, projected, visible };
  });
}

// Native panel extents in 1080p HUD units. The keyboard has transparent
// margins and the central card has two thin line siblings, not a solid strip.
const CONTENT = {
  input: [[66, 0, 164, 34], [4, 38, 58, 34], [108, 38, 122, 34], [4, 76, 226, 72], [253, 38, 78, 114]],
  bottomDecoration: [[141, 0, 150, 204], [0, 152, 184, 1], [248, 152, 184, 1]],
};
function contentBoxes({ id, item, projected: { x, y, scale } }, bounds) {
  if (bounds[id]?.length) return bounds[id].map(r => ({
    x: x + r.x * item.w * scale, y: y + r.y * item.h * scale, w: r.w * item.w * scale, h: r.h * item.h * scale,
  }));
  if (!CONTENT[id]) return [{ x, y, w: item.w * scale, h: item.h * scale }];
  const unit = scale * REFERENCE_HEIGHT / 1080;
  return CONTENT[id].map(([left, top, w, h]) => ({ x: x + left * unit, y: y + top * unit, w: w * unit, h: h * unit }));
}

export function inspectPreviewItem(entries, selected, viewport, bounds = {}) {
  const entry = entries.find(e => e.id === selected);
  if (!entry) return null;
  const { item, projected } = entry;
  const pixels = length => Math.round(length * viewport.pixelHeight / viewport.height);
  const parts = contentBoxes(entry, bounds);
  const overlaps = [], intersections = [];
  if (entry.visible) for (const other of entries) {
    if (!other.visible || other === entry) continue;
    const count = intersections.length;
    for (const b of contentBoxes(other, bounds)) for (const a of parts) {
      const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y);
      const width = Math.min(a.x + a.w, b.x + b.w) - x;
      const height = Math.min(a.y + a.h, b.y + b.h) - y;
      if (width > 0.01 && height > 0.01) intersections.push({ left: x, top: y, width, height });
    }
    if (intersections.length > count) overlaps.push(other.id);
  }
  return {
    width: pixels(item.w * projected.scale), height: pixels(item.h * projected.scale),
    x: pixels(projected.x), y: pixels(projected.y),
    contentWidth: pixels(Math.max(...parts.map(r => r.x + r.w)) - Math.min(...parts.map(r => r.x))),
    contentHeight: pixels(Math.max(...parts.map(r => r.y + r.h)) - Math.min(...parts.map(r => r.y))),
    overlaps, intersections,
  };
}
