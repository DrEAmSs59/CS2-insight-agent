import { createRecordingDraft } from './recordingDraft.js';
import { describe, expect, it } from 'vitest';
import { DEFAULT_SETTINGS, ITEMS, INPUT_POSITIONS, getPlacement, isVisible, normalizePlacement, readDraft } from './previewModel.js';

describe('recording visual preview draft', () => {
  it('uses fixed positions when AnyHUD is off and restores the retained custom position on enable', () => {
    const layout = { input: { x: 100, y: 200, scale: 1.2, hidden: false } };
    expect(getPlacement('input', DEFAULT_SETTINGS, layout)).toMatchObject({ ...INPUT_POSITIONS.bottom_center, scale: 1 });
    expect(getPlacement('input', { ...DEFAULT_SETTINGS, anyhud: true }, layout)).toEqual(layout.input);
    expect(getPlacement('input', { ...DEFAULT_SETTINGS, inputPosition: 'weapon_right' }, {})).toMatchObject({ x: 1358, y: 521 });
  });
  it('never lets a layout override disabled feature settings', () => {
    const settings = { ...DEFAULT_SETTINGS, anyhud: true, chat: false };
    expect(isVisible('chat', settings, { chat: { hidden: false } }, {})).toBe(false);
    expect(isVisible('voice', settings, { voice: { hidden: true } }, {})).toBe(false);
    expect(isVisible('voice', { ...settings, anyhud: false }, { voice: { hidden: true } }, {})).toBe(true);
  });
  it('requires events for scoreboard and killfeed even if the feature is enabled', () => {
    expect(isVisible('scoreboard', {...DEFAULT_SETTINGS,scoreboard:true}, {}, { scoreboard: false })).toBe(false);
    expect(isVisible('scoreboard', {...DEFAULT_SETTINGS,scoreboard:true}, {}, { scoreboard: true })).toBe(true);
    expect(isVisible('killfeed', DEFAULT_SETTINGS, {}, { kills: 0 })).toBe(false);
    expect(isVisible('killfeed', DEFAULT_SETTINGS, {}, { kills: 3 })).toBe(true);
  });
  it('keeps scaled components within the preview', () => {
    const placement = normalizePlacement('input', { x: 2000, y: -10, scale: 3 });
    expect(placement).toEqual({ x: 1680 - ITEMS.input.w * 1.75, y: 0, scale: 1.75, hidden: false });
    for (const id of Object.keys(ITEMS)) {
      const p = normalizePlacement(id, { x: 9999, y: 9999, scale: 1.75 });
      expect(p.x + ITEMS[id].w * p.scale).toBeLessThanOrEqual(1680);
      expect(p.y + ITEMS[id].h * p.scale).toBeLessThanOrEqual(1050);
    }
  });
  it('recovers corrupt or unsupported storage without leaking values into the recording config', () => {
    for (const raw of ['bad json', 'null', '{"version":2}', '{"version":1}']) {
      expect(readDraft(raw)).toEqual({ recording: createRecordingDraft(), anyhud: false, layout: {} });
    }
    const draft = readDraft(JSON.stringify({ version: 2, anyhud: true, recording: { warmup: { radar: false, pov_voice_mode: 'team' } }, layout: { input: { x: -20, y: 9900, scale: 0 }, unknown: {} } }));
    expect(draft.anyhud).toBe(true);
    expect(draft.recording.warmup.radar).toBeUndefined();
    expect(draft.layout.input).toEqual({ x: 0, y: 1050 - ITEMS.input.h * .5, scale: 0.5, hidden: false });
    expect(draft.layout.unknown).toBeUndefined();
  });
});
