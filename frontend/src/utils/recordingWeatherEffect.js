import { isLayeredScene, readScene } from "./recordingMapAppearance.js";

export const DEFAULT_RECORDING_WEATHER_EFFECT = "default";
export const SNOW_RECORDING_WEATHER_EFFECT = "snow";
export const RAIN_RECORDING_WEATHER_EFFECT = "rain";
export const NIGHT_STORM_RECORDING_WEATHER_EFFECT = "night_storm";

export const RECORDING_WEATHER_EFFECT_OPTIONS = Object.freeze([
  DEFAULT_RECORDING_WEATHER_EFFECT,
  RAIN_RECORDING_WEATHER_EFFECT,
  SNOW_RECORDING_WEATHER_EFFECT,
  NIGHT_STORM_RECORDING_WEATHER_EFFECT,
  "downpour", "thunderstorm", "sleet", "blizzard", "thundersnow",
]);

const RECORDING_WEATHER_EFFECT_SET = new Set(RECORDING_WEATHER_EFFECT_OPTIONS);

export function isRecordingWeatherEffectId(value) {
  return typeof value === "string" && (RECORDING_WEATHER_EFFECT_SET.has(value) || isLayeredScene(value));
}

export function normalizeRecordingWeatherEffectId(value) {
  const normalized = typeof value === "string" ? value.trim().toLowerCase() : "";
  return isRecordingWeatherEffectId(normalized)
    ? normalized
    : DEFAULT_RECORDING_WEATHER_EFFECT;
}

// The obsolete rain_puddles field can coexist with newer, explicit scene options.
export function migrateLegacyRainWeather(value) {
  const weather = normalizeRecordingWeatherEffectId(value);
  const scene = readScene(weather);
  return scene.dynamicShadows || scene.ground === "soaked" || scene.light === "sand"
    ? weather : RAIN_RECORDING_WEATHER_EFFECT;
}
