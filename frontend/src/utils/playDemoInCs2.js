import API from "../api/api.js";
import { messageFromApiCode, parseApiDetail } from "./apiErrorMessages.js";
import { normalizeRecordingSkyboxId } from "./recordingSkybox.js";
import {
  DEFAULT_RECORDING_MAP_MATERIAL,
  normalizeRecordingMapMaterialId,
  RAIN_PUDDLES_MAP_MATERIAL,
} from "./recordingMapMaterial.js";
import {
  normalizeRecordingWeatherEffectId,
  migrateLegacyRainWeather,
} from "./recordingWeatherEffect.js";

export async function getDemoPlaybackPreflight({ id, path } = {}) {
  const demoId = Number(id);
  const params = Number.isFinite(demoId) && demoId > 0 ? { demo_id: demoId }
    : typeof path === "string" && path.trim() ? { path: path.trim() } : null;
  const url = "/demo/playback/preflight";
  const { data } = params ? await API.get(url, { params }) : await API.get(url);
  return data || {};
}

export async function getDemoPlaybackStatus(sessionId) {
  const { data } = await API.get("/demo/playback/status", { params: { session_id: String(sessionId || "") } });
  return data || {};
}

/**
 * 启动 CS2 播放 Demo。优先库内 id，否则按 path。
 * @param {{ id?: number | string | null, path?: string | null }} opts
 */
export async function playDemoInCs2({ id = null, path = null, advancedPlayback = null, povHud = null } = {}) {
  const playback = advancedPlayback || povHud;
  const legacyRainMaterial = String(playback?.map_material_id || "").trim().toLowerCase()
    === RAIN_PUDDLES_MAP_MATERIAL;
  const mapMaterialId = legacyRainMaterial
    ? DEFAULT_RECORDING_MAP_MATERIAL
    : normalizeRecordingMapMaterialId(playback?.map_material_id);
  const weatherEffectId = legacyRainMaterial
    ? migrateLegacyRainWeather(playback?.weather_effect_id)
    : normalizeRecordingWeatherEffectId(playback?.weather_effect_id);
  const body = {
    ...(playback?.player_aliases && Object.keys(playback.player_aliases).length
      ? { player_aliases: playback.player_aliases }
      : {}),
    pov_hud: {
      enabled: !!playback?.enabled,
      radar_mode: Number(playback?.radar_mode) === -1 ? -1 : 0,
      teamcounter_numeric: !!playback?.teamcounter_numeric,
      skybox_id: normalizeRecordingSkyboxId(playback?.skybox_id),
      ...(playback?.enabled ? {
        input_hud_enabled: true,
        input_hud_position: "bottom_center",
        input_hud_display_mode: "hybrid",
        input_hud_scale_percent: 100,
        input_audio_enabled: playback?.input_audio_enabled === true,
        input_audio_volume_percent: 100,
      } : {}),
    },
    map_material: {
      id: mapMaterialId,
    },
    weather_effect: {
      id: weatherEffectId,
    },
  };
  const demoId = id != null && String(id).trim() !== "" ? Number(id) : null;
  if (demoId != null && Number.isFinite(demoId) && demoId > 0) {
    const { data } = await API.post(`/demos/${demoId}/play`, body);
    return data || {};
  }
  const p = typeof path === "string" ? path.trim() : "";
  if (!p) {
    throw new Error("缺少可播放的 Demo（无 id / path）");
  }
  const { data } = await API.post("/demo/play", { path: p, ...body });
  return data || {};
}

export function playDemoErrorLabel(error, t = null) {
  const detail = error?.response?.data?.detail;
  const { code, params } = parseApiDetail(detail);
  const translated = typeof t === "function" ? messageFromApiCode(code, t, params) : null;
  if (translated) return translated;
  if (typeof detail === "string" && detail.trim()) return detail.trim();
  if (Array.isArray(detail)) {
    return detail
      .map((x) => (typeof x === "object" && x?.msg ? x.msg : String(x)))
      .join("；");
  }
  return error?.message || String(error || "unknown error");
}
