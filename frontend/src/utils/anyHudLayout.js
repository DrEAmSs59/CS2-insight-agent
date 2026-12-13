import { crosshairPreset } from './anyHudCrosshair.js';

// Shared persisted layout contract. Positions are fractions of available travel,
// before the final OBS/HLAE output stretch or letterboxing.
export function normalizeAnyHudLayout(value) {
  if (value == null) return null;
  if (value.version !== 2 || typeof value.components !== 'object' || !value.components || Array.isArray(value.components)) throw new Error('AnyHUD 布局格式无效');
  if (value.enabled !== undefined && typeof value.enabled !== 'boolean') throw new Error('AnyHUD 开关格式无效');
  if (value.defaultVisible !== undefined && typeof value.defaultVisible !== 'boolean') throw new Error('AnyHUD 显示设置无效');
  if (value.coordinateSpace !== undefined && !['travel','viewport'].includes(value.coordinateSpace)) throw new Error('AnyHUD 坐标格式无效');
  if (value.crosshairPreset != null && !crosshairPreset(value.crosshairPreset)) throw new Error('AnyHUD 准星预设无效');
  const components = {};
  if (Object.keys(value.components).length > 4096) throw new Error('AnyHUD 组件过多');
  for (const [key, item] of Object.entries(value.components)) {
    if (!/^[a-zA-Z0-9_./:-]{1,1024}$/.test(key) || !item || typeof item !== 'object') throw new Error('AnyHUD 组件格式无效');
    const out = {};
    if (item.visible != null) {
      if (typeof item.visible !== 'boolean') throw new Error('AnyHUD 组件显示设置无效');
      out.visible = item.visible;
    }
    if (item.placement != null) {
      const { x, y, scale } = item.placement;
      if (![x, y, scale].every(Number.isFinite) || x < 0 || x > 1 || y < 0 || y > 1 || scale < .5 || scale > 1.75) throw new Error('AnyHUD 坐标或缩放超出范围');
      out.placement = { x, y, scale };
    }
    components[key] = out;
  }
  return { version: 2, coordinateSpace: value.coordinateSpace || 'travel', enabled: value.enabled !== false, defaultVisible: value.defaultVisible !== false, components,
    ...(value.crosshairPreset != null ? { crosshairPreset: value.crosshairPreset } : {}) };
}
