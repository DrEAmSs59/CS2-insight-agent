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
  if (id === 'identity') return { ...item, x:630, y:965, w:430, h:85 };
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
export function getPlacement(id, settings, layout) {
  if (settings.anyhud && layout[id]) return normalizePlacement(id, layout[id], settings);
  return normalizePlacement(id, id === 'input' ? INPUT_POSITIONS[settings.inputPosition] : {}, settings);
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
