// Fixed native CS2 crosshair; presets differ only in RGB.
export const CROSSHAIR_PRESETS = [
  { id: 'white', label: '白色', color: '#FFFFFF' },
  { id: 'green', label: '绿色', color: '#00FF00' },
  { id: 'cyan', label: '淡蓝色', color: '#00FFFF' },
  { id: 'yellow', label: '黄色', color: '#FFFF00' },
  { id: 'none', label: '无准星', color: '#FFFFFF', hidden: true },
];
export const crosshairPreset = id => CROSSHAIR_PRESETS.find(preset => preset.id === id);
