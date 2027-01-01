import { RECORD_WARMUP_DEFAULT_OPTIONS, RECORD_WARMUP_DEFAULT_OBS_TRANSITION } from '../../components/recordingQueue/recordingWarmupDefaults.js';
import { weatherEnvironment } from '../../utils/recordingMapAppearance.js';
import { normalizeMapOverrides } from '../../utils/recordingMapOverrides.js';
import { PREVIEW_PLAYER_NAMES } from './previewPlayers.js';

export function createRecordingDraft() {
  return {
    warmup: { ...RECORD_WARMUP_DEFAULT_OPTIONS },
    // Preview-only numeric exploration; OBS recording still has its original 68 switch.
    cameraPreview: { viewmodelFov: 68 },
    presetPacing: {},
    povEnabled: true,
    skyboxId: 'default', mapMaterialId: 'default', weatherEffectId: 'default',
    mapOverrides: {},
    transition: { ...RECORD_WARMUP_DEFAULT_OBS_TRANSITION },
    launchArgs: '', consoleLines: '',
    aliases: { enabled: false, drafts: {} },
  };
}
function typedCopy(defaults, saved) {
  return Object.fromEntries(Object.entries(defaults).map(([key, value]) => {
    const incoming = saved?.[key];
    if (value && typeof value === 'object') return [key, typedCopy(value, incoming)];
    return [key, typeof incoming === typeof value && (typeof incoming !== 'number' || Number.isFinite(incoming)) ? incoming : value];
  }));
}
export function normalizeRecordingDraft(raw) {
  const draft = typedCopy(createRecordingDraft(), raw);
  draft.mapOverrides = normalizeMapOverrides(raw?.mapOverrides);
  draft.cameraPreview.viewmodelFov = Math.min(68, Math.max(60, draft.cameraPreview.viewmodelFov));
  // Preserve imported pacing even though this preview does not edit the recording timeline.
  draft.presetPacing = raw?.presetPacing && typeof raw.presetPacing === 'object' && !Array.isArray(raw.presetPacing)
    ? { ...raw.presetPacing } : {};
  draft.aliases.drafts = Object.fromEntries(Object.entries(raw?.aliases?.drafts || {})
    .filter(([, names]) => names && typeof names === 'object' && !Array.isArray(names))
    .map(([key, names]) => [key, Object.fromEntries(Object.entries(names).filter(([, name]) => typeof name === 'string'))]));
  return draft;
}
// Only existing recording fields decide the fixed HUD. These are render values,
// not additional user-facing switches or recording configuration fields.
export function previewSettings(recording, anyhud = false) {
  const w = recording.warmup;
  const pov = recording.povEnabled;
  const simple = !pov && w.cl_draw_only_deathnotices;
  const weather = weatherEnvironment(recording.weatherEffectId);
  // Reference captures cover the base weather families; retain the exact
  // selected variant in recording settings for the actual game session.
  const environment = weather && weather !== 'default' ? weather
    : recording.mapMaterialId.startsWith('waxed_reflection') ? 'waxed_reflection' : 'default';
  return {
    anyhud, pov,
    playerNames: PREVIEW_PLAYER_NAMES.map((name, index) => recording.aliases?.enabled
      ? recording.aliases.drafts?.preview?.[`preview-player-${index}`]?.trim() || name : name),
    radar: !simple, topbar: !simple, health: !simple, money: !simple,
    ammo: !simple, weapons: !simple, identity: !simple, crosshair: !simple,
    bottomDecoration: pov && !simple,
    killfeed: true, persistent: w.persistent_killfeed,
    numeric: pov && w.pov_teamcounter_numeric,
    chat: !w.tv_nochat, radio: pov, voice: w.pov_voice_mode !== 'mute', voiceMode: w.pov_voice_mode,
    xray: w.spec_show_xray, hideTarget: w.hud_showtargetid_hide, hideClanTags: w.hide_clan_tags,
    demoPlayback: !w.hide_demo_playback_ui, grenadePip: !w.hide_grenade_trajectory_pip,
    stats: false, death: false,
    scoreboard: !pov,
    flash: true, flashOpacity: pov ? 1 : w.apply_spectator_flashbang_opacity ? w.spectator_flashbang_opacity : 0.6,
    input: w.input_hud_enabled, inputPosition: w.input_hud_position, inputMode: 'hybrid',
    environment: ({ default: 'normal', waxed_reflection: 'waxed', night_storm: 'night' })[environment] || environment,
  };
}
