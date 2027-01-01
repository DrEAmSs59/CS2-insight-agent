import { buildRecordingPresetFile, parseRecordingPresetFile } from '../../utils/recordingPresetJson.js';
import { RECORD_WARMUP_DEFAULT_OPTIONS } from '../../components/recordingQueue/recordingWarmupDefaults.js';
import { warmupUiOptsToPersisted, validateWarmupResolution } from '../../utils/warmupDefaults.js';

// Use the existing share contract, without adding preview-only fields to its schema.
export function exportPreviewPreset(recording) {
  const preset = {
    recording_global_pacing: recording.presetPacing || {},
    default_record_warmup: warmupUiOptsToPersisted(recording.warmup),
    cs2_extra_launch_args: recording.launchArgs,
    record_inject_console_lines: recording.consoleLines,
    obs_transition_enabled: recording.transition.enabled,
    obs_transition_name: recording.transition.name,
    obs_transition_duration_ms: Number(recording.transition.durationMs),
    experimental_pov_enabled: recording.povEnabled,
    recording_skybox: recording.skyboxId,
    recording_map_material: recording.mapMaterialId,
    recording_map_overrides: recording.mapOverrides || {},
    recording_weather_effect: recording.weatherEffectId,
  };
  return buildRecordingPresetFile(parseRecordingPresetFile(buildRecordingPresetFile(preset), RECORD_WARMUP_DEFAULT_OPTIONS));
}

export function importPreviewPreset(file, current) {
  const preset = parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS);
  const resolution = validateWarmupResolution(preset.default_record_warmup);
  if (!resolution.ok) {
    const error = new Error('Invalid resolution');
    error.messageKey = resolution.messageKey;
    error.messageParams = resolution.messageParams;
    throw error;
  }
  return {
    ...current,
    presetPacing: preset.recording_global_pacing,
    warmup: preset.default_record_warmup,
    cameraPreview: { ...current.cameraPreview, viewmodelFov: 68 },
    launchArgs: preset.cs2_extra_launch_args,
    consoleLines: preset.record_inject_console_lines,
    transition: { enabled: preset.obs_transition_enabled, name: preset.obs_transition_name, durationMs: preset.obs_transition_duration_ms },
    povEnabled: preset.experimental_pov_enabled,
    skyboxId: preset.recording_skybox,
    mapMaterialId: preset.recording_map_material,
    mapOverrides: preset.recording_map_overrides || {},
    weatherEffectId: preset.recording_weather_effect,
  };
}
