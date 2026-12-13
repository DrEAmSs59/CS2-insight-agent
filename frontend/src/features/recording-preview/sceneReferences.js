// Captured in CS2 2000952 at one Dust2 A-site position. FOV remains a
// continuous camera projection; these files are appearance layers, not FOV frames.
import { normalizeRecordingWeatherEffectId as weatherEnvironment } from '../../utils/recordingWeatherEffect.js';
export const REFERENCE_ASSETS = '/recording-preview/game-reference/';
const SKIES = new Set(['chroma_green', 'chroma_blue', 'cartoon', ...Array.from({ length: 10 }, (_, i) => `cartoon${i + 1}`)]);
export function sceneReference(recording, thirdPerson = false) {
  const weather = weatherEnvironment(recording.weatherEffectId);
  const appearance = weather === 'rain' ? weather
    : recording.mapMaterialId?.startsWith('waxed_reflection') ? 'waxed_reflection'
    : recording.mapMaterialId === 'rain_puddles' ? 'rain' : 'default';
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
