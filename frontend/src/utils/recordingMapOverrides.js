import { isRecordingMapMaterialId, normalizeRecordingMapMaterialId } from "./recordingMapMaterial.js";
import { isRecordingWeatherEffectId, normalizeRecordingWeatherEffectId } from "./recordingWeatherEffect.js";

// Keep Demo header paths and short names consistent with app.demo_map_name.
export function normalizeMapKey(raw) {
  if (typeof raw !== "string") return "";
  const name = raw.trim().toLowerCase().split(/[\\/]/).pop().replace(/\.(?:bsp|vpk)$/, "");
  if (name === "unknown") return name;
  const key = /^(?:de|cs|ar)_/.test(name) ? name : "de_" + name;
  return key.length <= 128 && /^(?:de|cs|ar)_[a-z0-9][a-z0-9_-]*$/.test(key) ? key : "";
}

const isObject = value => value !== null && typeof value === "object" && !Array.isArray(value);

function snapshot(value) {
  if (!isObject(value) || Object.keys(value).length !== 2) return null;
  const effect = typeof value.recording_weather_effect === "string" && value.recording_weather_effect.trim().toLowerCase();
  const material = typeof value.recording_map_material === "string" && value.recording_map_material.trim().toLowerCase();
  if (!isRecordingWeatherEffectId(effect) || !isRecordingMapMaterialId(material)) return null;
  return {
    recording_weather_effect: effect === "fx2.day.dry.000" ? "default" : effect,
    recording_map_material: material,
  };
}

// Be tolerant of obsolete local drafts. Explicit imports reject a malformed or
// ambiguous map rather than silently changing which scene will be recorded.
export function normalizeMapOverrides(raw, { strict = false } = {}) {
  if (!isObject(raw)) {
    if (strict) throw new TypeError("recording_map_overrides");
    return {};
  }
  const result = {};
  for (const [key, value] of Object.entries(raw)) {
    const name = normalizeMapKey(key);
    const settings = snapshot(value);
    if (!name || !settings || Object.hasOwn(result, name)) {
      if (strict) throw new TypeError("recording_map_overrides");
      continue;
    }
    result[name] = settings;
  }
  return result;
}

export function resolveMapAppearance(payload, map) {
  const key = normalizeMapKey(map);
  const overrides = payload?.recording_map_overrides;
  const selected = key && (snapshot(overrides?.[key]) || normalizeMapOverrides(overrides)[key]);
  return selected || {
    recording_weather_effect: normalizeRecordingWeatherEffectId(payload?.recording_weather_effect),
    recording_map_material: normalizeRecordingMapMaterialId(payload?.recording_map_material),
  };
}
