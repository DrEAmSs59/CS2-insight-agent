import { normalizeMapOverrides } from "./recordingMapOverrides.js";
import { normalizeAnyHudLayout } from "./anyHudLayout.js";
import { normalizeRecordingSkyboxId } from "./recordingSkybox.js";
import { normalizeRecordingMapMaterialId } from "./recordingMapMaterial.js";
import { normalizeRecordingWeatherEffectId } from "./recordingWeatherEffect.js";
import { normalizePovVoiceMode } from "./povVoiceMode.js";
import { normalizeInputHudPosition } from "./inputHudPlacement.js";

function gcdInt(a, b) {
  let x = Math.abs(a);
  let y = Math.abs(b);
  while (y) {
    const t = y;
    y = x % y;
    x = t;
  }
  return x || 1;
}

/** @param {number} w @param {number} h @param {"4:3"|"16:9"|"16:10"} aspect */
function resolutionMatchesAspect(w, h, aspect) {
  const g = gcdInt(w, h);
  const wn = Math.floor(w / g);
  const hn = Math.floor(h / g);
  if (aspect === "4:3") {
    if (wn * 3 === hn * 4) return true;
    return wn * 4 === hn * 5;
  }
  if (aspect === "16:9") return wn * 9 === hn * 16;
  if (aspect === "16:10") return wn * 10 === hn * 16;
  return false;
}

/**
 * 启动分辨率与屏幕比例校验（与 RecordWarmupModal 提交逻辑一致）。
 * @param {Record<string, unknown>} opts 需含 aspect_ratio、resolution_width、resolution_height
 * @returns {{ ok: true } | { ok: false, message: string }}
 */
export function validateWarmupResolution(opts) {
  const arRaw = String(opts.aspect_ratio ?? "").trim();
  /** @type {"" | "4:3" | "16:9" | "16:10"} */
  const ar =
    arRaw === "4:3" || arRaw === "16:9" || arRaw === "16:10" ? arRaw : "";

  const w = String(opts.resolution_width ?? "").trim();
  const h = String(opts.resolution_height ?? "").trim();
  const rw = w ? parseInt(w, 10) : null;
  const rh = h ? parseInt(h, 10) : null;

  if ((rw != null && Number.isNaN(rw)) || (rh != null && Number.isNaN(rh))) {
    return { ok: false, messageKey: "record.validResolutionNaN" };
  }
  if ((rw != null && rw <= 0) || (rh != null && rh <= 0)) {
    return { ok: false, messageKey: "record.validResolutionPositive" };
  }
  if ((rw != null) !== (rh != null)) {
    return { ok: false, messageKey: "record.validResolutionBothOrNone" };
  }
  if (ar && (rw == null || rh == null)) {
    return { ok: false, messageKey: "record.validResolutionNeedsBothWhenAr" };
  }
  if (rw != null && rh != null && !ar) {
    return { ok: false, messageKey: "record.validResolutionNeedsAr" };
  }
  if (rw != null && rh != null && ar && !resolutionMatchesAspect(rw, rh, ar)) {
    return {
      ok: false,
      messageKey: "record.validResolutionMismatch",
      messageParams: { w: rw, h: rh, ar },
    };
  }
  return { ok: true };
}

/** CS2 默认观战闪光弹亮度 */
export const SPECTATOR_FLASHBANG_OPACITY_DEFAULT = 0.6;

/** @param {unknown} n */
export function clampSpectatorFlashbangOpacity(n) {
  const x = Number(n);
  if (!Number.isFinite(x)) return SPECTATOR_FLASHBANG_OPACITY_DEFAULT;
  return Math.min(1, Math.max(0.2, x));
}

/**
 * POV 录制强制 1.0；否则仅在勾选应用时返回钳制后的值。
 * @param {Record<string, unknown>} opts
 * @param {boolean} povEnabled
 * @returns {number | null}
 */
export function effectiveSpectatorFlashbangOpacity(opts, povEnabled) {
  if (povEnabled) return 1;
  if (!opts.apply_spectator_flashbang_opacity) return null;
  return clampSpectatorFlashbangOpacity(opts.spectator_flashbang_opacity);
}

/**
 * 将「录制前观战」UI 状态（与 RecordWarmupModal DEFAULT_OPTIONS 对齐）转为写入配置的扁平对象。
 * @param {Record<string, unknown>} opts
 * @param {{ povEnabled?: boolean }} [extra]
 */
export function warmupUiOptsToPersisted(opts) {
  const rw = opts.resolution_width;
  const rh = opts.resolution_height;
  const fov = opts.fov_cs_debug;
  const hasFov = !!opts.apply_fov && fov != null && Number.isFinite(Number(fov));
  const hasFlash = !!opts.apply_spectator_flashbang_opacity;
  return {
    anyhud: normalizeAnyHudLayout(opts.anyhud),
    cl_draw_only_deathnotices: !!opts.cl_draw_only_deathnotices,
    hud_showtargetid_hide: !!opts.hud_showtargetid_hide,
    hide_clan_tags: opts.hide_clan_tags !== false,
    persistent_killfeed: !!opts.persistent_killfeed,
    tv_nochat: !!opts.tv_nochat,
    spec_show_xray:
      opts.spec_show_xray === true ||
      opts.spec_show_xray === 1 ||
      opts.spec_show_xray === "1",
    apply_fov: hasFov,
    fov_cs_debug: hasFov ? Number(fov) : 90,
    viewmodel_fov_68: !!opts.viewmodel_fov_68,
    third_person_camera: !!opts.third_person_camera,
    apply_spectator_flashbang_opacity: hasFlash,
    spectator_flashbang_opacity: hasFlash
      ? clampSpectatorFlashbangOpacity(opts.spectator_flashbang_opacity)
      : SPECTATOR_FLASHBANG_OPACITY_DEFAULT,
    hide_demo_playback_ui: !!opts.hide_demo_playback_ui,
    hide_grenade_trajectory_pip: !!opts.hide_grenade_trajectory_pip,
    aspect_ratio: opts.aspect_ratio != null ? String(opts.aspect_ratio) : "",
    resolution_width: rw != null && rw !== "" ? String(rw) : "",
    resolution_height: rh != null && rh !== "" ? String(rh) : "",
    pov_radar_mode: 0,
    pov_teamcounter_numeric: !!opts.pov_teamcounter_numeric,
    pov_voice_mode: normalizePovVoiceMode(opts.pov_voice_mode, opts.pov_voice_disabled === true),
    input_hud_enabled: opts.input_hud_enabled !== false,
    input_hud_position: normalizeInputHudPosition(opts.input_hud_position),
    input_hud_display_mode: "hybrid",
    input_audio_enabled: opts.input_audio_enabled === true,
    combat_stats_hud_enabled: opts.combat_stats_hud_enabled !== false,
  };
}

/**
 * 批量录制确认时的 API 载荷 → 配置扁平对象（分辨率等为 API 形态）。
 * @param {Record<string, unknown>} warmup
 */
export function warmupApiPayloadToPersisted(warmup) {
  const rw = warmup.resolution_width;
  const rh = warmup.resolution_height;
  const fov = warmup.fov_cs_debug;
  const hasFov = fov != null && Number.isFinite(Number(fov));
  const fb = warmup.spectator_flashbang_opacity;
  const hasFlash =
    fb != null && Number.isFinite(Number(fb)) && Number(fb) >= 0.2 && Number(fb) <= 1;
  return {
    anyhud: normalizeAnyHudLayout(warmup.anyhud),
    cl_draw_only_deathnotices: !!warmup.cl_draw_only_deathnotices,
    hud_showtargetid_hide: !!warmup.hud_showtargetid_hide,
    hide_clan_tags: warmup.hide_clan_tags !== false,
    persistent_killfeed: !!warmup.persistent_killfeed,
    tv_nochat: !!warmup.tv_nochat,
    spec_show_xray:
      warmup.spec_show_xray === 1 ||
      warmup.spec_show_xray === true ||
      warmup.spec_show_xray === "1",
    apply_fov: hasFov,
    fov_cs_debug: hasFov ? Number(fov) : 90,
    viewmodel_fov_68: !!warmup.viewmodel_fov_68,
    third_person_camera: !!warmup.third_person_camera,
    apply_spectator_flashbang_opacity: hasFlash,
    spectator_flashbang_opacity: hasFlash
      ? clampSpectatorFlashbangOpacity(fb)
      : SPECTATOR_FLASHBANG_OPACITY_DEFAULT,
    hide_demo_playback_ui: !!warmup.hide_demo_playback_ui,
    hide_grenade_trajectory_pip: !!warmup.hide_grenade_trajectory_pip,
    aspect_ratio: warmup.aspect_ratio != null ? String(warmup.aspect_ratio) : "",
    resolution_width: rw != null && rw !== "" ? String(rw) : "",
    resolution_height: rh != null && rh !== "" ? String(rh) : "",
    pov_radar_mode: 0,
    pov_teamcounter_numeric: !!warmup.pov_teamcounter_numeric,
    pov_voice_mode: normalizePovVoiceMode(
      warmup.pov_voice_mode,
      warmup.pov_voice_disabled === true,
    ),
  };
}

/**
 * Returns the formatted resolution string (e.g. "1920×1440") when both width and
 * height are filled, or an i18n key string for the hint text otherwise.
 * Callers should display the return value directly when it contains "×",
 * or pass it through `t()` when it is a "record.*" key.
 */
export function formatResolutionSummary(aspectRatio, wStr, hStr) {
  const w = String(wStr || "").trim();
  const h = String(hStr || "").trim();
  if (w && h) return `${w}×${h}`;
  const ar = String(aspectRatio || "").trim();
  if (ar === "4:3") return "record.resSummaryHint43";
  if (ar === "16:9") return "record.resSummaryHint169";
  if (ar === "16:10") return "record.resSummaryHint1610";
  return "record.resSummaryNone";
}

/** Returns an i18n key for the aspect ratio hint. */
export function aspectHint(aspectRatio) {
  const ar = String(aspectRatio || "").trim();
  if (ar === "4:3") return "record.aspectHint43";
  if (ar === "16:9") return "record.aspectHint169";
  if (ar === "16:10") return "record.aspectHint1610";
  return "record.aspectHintNone";
}

/** Returns an i18n key for the aspect ratio export hint. */
export function aspectExportHint(aspectRatio) {
  const ar = String(aspectRatio || "").trim();
  if (ar === "4:3") return "record.aspectExportHint43";
  if (ar === "16:9") return "record.aspectExportHint169";
  if (ar === "16:10") return "record.aspectExportHint1610";
  return "record.aspectExportHintNone";
}

/**
 * 录制前弹窗确认载荷：拆出仅本次录制使用的字段，其余送入 POST warmup。
 * @param {Record<string, unknown>} payload
 */
export function splitRecordWarmupConfirmPayload(payload) {
  const src = payload && typeof payload === "object" ? payload : {};
  const {
    session_cs2_extra_launch_args,
    session_record_inject_console_lines,
    experimental_pov_enabled,
    recording_skybox,
    recording_map_material,
    recording_map_overrides,
    recording_weather_effect,
    obs_transition_enabled,
    obs_transition_name,
    obs_transition_duration_ms,
    input_hud_enabled,
    input_hud_position,
    input_hud_display_mode,
    input_audio_enabled,
    combat_stats_hud_enabled,
    player_aliases_by_demo,
    ...warmupForApi
  } = src;
  return {
    warmupForApi,
    session: {
      player_aliases_by_demo: player_aliases_by_demo || {},
      cs2_extra_launch_args:
        typeof session_cs2_extra_launch_args === "string"
          ? session_cs2_extra_launch_args
          : undefined,
      record_inject_console_lines:
        typeof session_record_inject_console_lines === "string"
          ? session_record_inject_console_lines
          : undefined,
      experimental_pov_enabled: !!experimental_pov_enabled,
      recording_skybox: normalizeRecordingSkyboxId(recording_skybox),
      recording_map_material: normalizeRecordingMapMaterialId(recording_map_material),
      recording_map_overrides: normalizeMapOverrides(recording_map_overrides),
      recording_weather_effect: normalizeRecordingWeatherEffectId(recording_weather_effect),
      obs_transition_enabled,
      obs_transition_name,
      obs_transition_duration_ms,
      input_hud_enabled: typeof input_hud_enabled === "boolean" ? input_hud_enabled : true,
      input_hud_position: normalizeInputHudPosition(input_hud_position),
      input_hud_display_mode: "hybrid",
      input_audio_enabled: typeof input_audio_enabled === "boolean" ? input_audio_enabled : false,
      combat_stats_hud_enabled:
        typeof combat_stats_hud_enabled === "boolean" ? combat_stats_hud_enabled : true,
    },
  };
}
