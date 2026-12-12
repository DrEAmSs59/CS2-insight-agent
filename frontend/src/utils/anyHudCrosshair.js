// Fixed native CS2 crosshair; presets differ only in RGB.
export const CROSSHAIR_PRESETS = [
  { id: 'white', labelKey: 'record.preview.crosshair.white', color: '#FFFFFF' },
  { id: 'green', labelKey: 'record.preview.crosshair.green', color: '#00FF00' },
  { id: 'cyan', labelKey: 'record.preview.crosshair.cyan', color: '#00FFFF' },
  { id: 'yellow', labelKey: 'record.preview.crosshair.yellow', color: '#FFFF00' },
  { id: 'none', labelKey: 'record.preview.crosshair.none', color: '#FFFFFF', hidden: true },
];
export const crosshairPreset = id => CROSSHAIR_PRESETS.find(preset => preset.id === id);
