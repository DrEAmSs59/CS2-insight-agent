// Standalone preview draft; embedded AnyHUD uses the validated recording layout.
import { createRecordingDraft, normalizeRecordingDraft, previewSettings } from './recordingDraft.js';
export const STORAGE_KEY = 'insight.recording-visual-preview.v2';
export const DEFAULT_SETTINGS = previewSettings(createRecordingDraft());
// CS2 2000952 native panel anchors measured at 1920x1080. Sizes use the
// 1680x945 preview plane; saved legacy Y uses the historical 1050 travel plane.
export const ITEMS = {
  radar: { name: '雷达与地点', x: 0, y: 0, w: 262.5, h: 248.5 },
  topbar: { name: '头像与回合信息', x: 549.5, y: 3.5, w: 581, h: 154 },
  killfeed: { name: '击杀信息', x: 1270, y: 95, w: 414.75, h: 152.25 },
  money: { name: '金钱', x: 0, y: 980, w: 178.5, h: 70 },
  health: { name: '生命与护甲', x: 535.5, y: 971.333333, w: 101.5, h: 63 },
  ammo: { name: '弹药', x: 1043, y: 971.333333, w: 115.5, h: 63 },
  weapons: { name: '装备栏', x: 1412.25, y: 688.4554973821989, w: 267.75, h: 276.5 },
  bottomDecoration: { name: '底部卡牌、横条与阵营标识', x: 651, y: 871.5, w: 378, h: 178.5 },
  identity: { name: '阵营／观战名片', x: 812, y: 974, w: 56, h: 56 },
  chat: { name: '聊天', x: 10, y: 805, w: 440, h: 80 },
  voice: { name: '语音提示', x: 12, y: 900, w: 360, h: 58 },
  input: { name: '键鼠显示', x: 679.4375, y: 783.4592696629213, w: 321.125, h: 166.25 },
  scoreboard: { name: 'TAB 积分板', x: 420, y: 256.375, w: 840, h: 537.25 },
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
  if (id === 'identity') return { ...item, name:'观战名片', x:638.75, y:971.333333, w:402.5, h:63 };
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
