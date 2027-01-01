import API from "../api/api.js";
import { readScene } from "./recordingMapAppearance.js";
import { normalizeMapKey, resolveMapAppearance } from "./recordingMapOverrides.js";
import { recordingMapSettings } from "./recordingSessionSettings.js";

const original = { recording_weather_effect: "default", recording_map_material: "default" };
const reasonKeys = {
  unknown_map: "record.mapQueue.unknownMap",
  unsupported_weather: "record.mapQueue.unsupportedWeather",
  unsupported_material: "record.mapQueue.unsupportedMaterial",
  missing_pack: "record.mapFxMissing",
  layers: "record.mapFxUpdateAvailable",
  soaked: "record.scene.soakedUnavailable",
  shadows: "record.scene.dynamicUnavailable",
  sand: "record.scene.sandUnavailable",
  unconfirmed_scene: "record.mapQueue.unconfirmedScene",
  invalid_pack: "record.mapFxIncomplete",
};

export function hasMapEffects(value) {
  return Boolean((value?.recording_weather_effect && value.recording_weather_effect !== "default") ||
    (value?.recording_map_material && value.recording_map_material !== "default"));
}

export function sceneLabels(item, t) {
  const scene = readScene(item.recording_weather_effect);
  const labels = [];
  function add(key, value, category = key) {
    labels.push(t(`record.scene.${key}`) + " · " + t(`record.scene.${category}.${value}`));
  }
  if (scene.light !== "day") add("light", scene.light);
  if (scene.dynamicShadows) labels.push(t("record.scene.dynamicShadows"));
  if (scene.ground !== "dry") add("ground", scene.ground);
  if (item.recording_map_material && item.recording_map_material !== "default") add("finish", item.recording_map_material);
  for (const key of ["rain", "snow", "bolt"]) {
    if (scene[key] !== "0") add(key, scene[key], "level");
  }
  return labels;
}

export function sceneSummary(item, t) {
  if (item.fallback) return t("record.mapQueue.fallback");
  return sceneLabels(item, t).join(" / ") || t("record.scene.light.day");
}

export function mapQueuePreview(requests, settings) {
  return requests.map(({ request_id, demo }) => {
    const map_name = normalizeMapKey(demo?.map_name) || "unknown";
    return { request_id, map_name, ...resolveMapAppearance(settings, map_name) };
  });
}

export function groupMapScenes(items) {
  const groups = new Map();
  for (const item of items) {
    const key = JSON.stringify([item.map_name, item.recording_weather_effect, item.recording_map_material, item.reasonKey]);
    if (!groups.has(key)) groups.set(key, { ...item, count: 0 });
    groups.get(key).count++;
  }
  return Array.from(groups.values());
}

// The server identifies actual Demo maps. A DTO label is only a preview.
export async function checkMapQueue(payload, requests, checkPack, chroma, signal) {
  const { data } = await API.post("recording/mapfx/preflight",
    { requests, ...recordingMapSettings(payload) }, { signal });
  const rows = data?.items;
  if (!Array.isArray(rows) || rows.length !== requests.length || rows.some((row, i) =>
    row?.request_id !== requests[i].request_id || !row.map_name ||
    !row.recording_weather_effect || !row.recording_map_material)) {
    throw new Error("Invalid MapFX preflight response");
  }
  const scenes = rows.map(item => readScene(item.recording_weather_effect));
  // Chroma depends on the workshop too, but stays independent of weather compatibility.
  if (chroma) scenes.push(readScene("default"));
  const reasons = (chroma || rows.some(hasMapEffects)) ? await checkPack(signal, scenes) : [];
  const items = rows.map((item, i) => ({
    ...item,
    reasonKey: (hasMapEffects(item) && reasons[i]) || reasonKeys[item.reason_code] ||
      (item.reason || item.reason_code ? "record.mapQueue.unsupported" : null),
  }));
  const identified = requests.map((request, index) => ({
    ...request, demo: { ...request.demo, map_name: rows[index].map_name },
  }));
  return { items, requests: identified, chromaReason: chroma ? reasons[rows.length] : null };
}

export function originalForConflicts(payload, plan) {
  const overrides = { ...payload.recording_map_overrides };
  const items = plan.items.map(item => {
    if (!item.reasonKey) return item;
    overrides[item.map_name] = { ...original };
    return { ...item, ...original, fallback: true };
  });
  return {
    payload: { ...payload, recording_map_overrides: overrides },
    plan: { ...plan, items },
  };
}
