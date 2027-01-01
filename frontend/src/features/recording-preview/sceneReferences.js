// Captured in CS2 2000952 at one Dust2 A-site position. FOV remains a
// continuous camera projection; these files are appearance layers, not FOV frames.
import { weatherEnvironment } from '../../utils/recordingMapAppearance.js';
export const REFERENCE_ASSETS = '/recording-preview/game-reference/';
// Illustrative tint for the existing dry Dust II sample, below any explicit sky override.
export function sandPreviewHaze(map) {
  if (map === 'de_ancient') return 'linear-gradient(#c6d0d999, #eff3f499 45%, transparent)';
  if (map === 'de_cache' || map === 'de_nuke') return 'linear-gradient(#3e616c99, #9abfc399 45%, transparent)';
  if (map === 'de_inferno') return 'linear-gradient(#7f696399, #c6ad9f99 45%, transparent)';
  return 'linear-gradient(#b06b2b99, #f6ce8599 45%, transparent)';
}
const SKIES = new Set(['chroma_green', 'chroma_blue', 'cartoon', ...Array.from({ length: 10 }, (_, i) => `cartoon${i + 1}`)]);
export function sceneReference(recording, thirdPerson = false) {
  const weather = weatherEnvironment(recording.weatherEffectId);
  const appearance = ['snow', 'rain', 'night_storm'].includes(weather) ? weather
    : recording.mapMaterialId?.startsWith('waxed_reflection') ? 'waxed_reflection'
    : recording.mapMaterialId === 'rain_puddles' && weather !== 'sand' ? 'rain' : 'default';
  const sky = recording.skyboxId;
  const mode = thirdPerson ? 'shoulder' : 'world';
  return {
    appearance, mode,
    background: `${REFERENCE_ASSETS}${appearance}-${mode}.webp`,
    sky: SKIES.has(sky) ? `${REFERENCE_ASSETS}sky-${sky}${thirdPerson ? '-shoulder' : ''}.webp` : null,
    mask: `${REFERENCE_ASSETS}${appearance}-${mode}-sky-mask.webp`,
    unsupportedSky: !!sky && sky !== 'default' && !SKIES.has(sky),
  };
}
