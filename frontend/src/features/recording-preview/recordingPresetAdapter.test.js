import { expect, it } from 'vitest';
import { createRecordingDraft, normalizeRecordingDraft } from './recordingDraft.js';
import { exportPreviewPreset, importPreviewPreset } from './recordingPresetAdapter.js';

it('round-trips a global wet scene, per-map sand and an explicit original through preview presets', () => {
  const draft = createRecordingDraft();
  draft.weatherEffectId = 'fx2.rain.soaked.100';
  draft.mapOverrides = {
    de_nuke: { recording_map_material: 'waxed_reflection', recording_weather_effect: 'fx2.sand.dry.000' },
    de_mirage: { recording_map_material: 'default', recording_weather_effect: 'default' },
  };
  const saved = exportPreviewPreset(normalizeRecordingDraft(draft));
  const restored = importPreviewPreset(saved, createRecordingDraft());
  expect(restored.mapOverrides).toEqual(draft.mapOverrides);
  expect(restored.weatherEffectId).toBe(draft.weatherEffectId);
  expect(restored.mapMaterialId).toBe('default');
});
