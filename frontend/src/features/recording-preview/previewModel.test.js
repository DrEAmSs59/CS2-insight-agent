import { previewViewport, projectHudPlacement } from './previewViewport.js';
import { layoutToPreview, previewToLayout } from './anyHudAdapter.js';
import { createRecordingDraft } from './recordingDraft.js';
import { describe, expect, it } from 'vitest';
import { DEFAULT_SETTINGS, ITEMS, INPUT_POSITIONS, getItem, getPlacement, inspectPreviewItem, isVisible, projectPreviewItems, normalizePlacement, readDraft } from './previewModel.js';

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

describe('native bottom HUD spacing', () => {
  it.each(['16:9', '16:10', '4:3'].flatMap(aspect => [[aspect,true],[aspect,false]]))('keeps health and ammo clear at %s (POV %s)', (aspect,pov) => {
    const recording = createRecordingDraft(); recording.warmup.aspect_ratio = aspect;
    const viewport = previewViewport(recording), settings = {...DEFAULT_SETTINGS, pov, anyhud:true};
    for (const saved of [null, {version:2,components:{health:{visible:true},ammo:{visible:true}}}]) {
      const layout = layoutToPreview(saved,settings,viewport);
      const bounds = id => {
        const item=getItem(id,settings), p=getPlacement(id,settings,layout,viewport);
        return {...projectHudPlacement(item,p,viewport),w:item.w};
      };
      const health=bounds('health'), ammo=bounds('ammo'), centre=bounds(pov ? 'bottomDecoration' : 'identity');
      expect(centre.x-health.x-health.w).toBeCloseTo(pov ? 14 : 1.75);
      expect(ammo.x-centre.x-centre.w).toBeCloseTo(pov ? 14 : 1.75);
      if(saved) {
        const roundtrip=previewToLayout(saved,layout,true,settings,viewport);
        expect(roundtrip.components.health.placement).toBeUndefined();
        expect(roundtrip.components.ammo.placement).toBeUndefined();
      }
    }
  });
});

it.each(['16:9','16:10','4:3'])('keeps the weapon-side input preview above equipment at %s', aspect => {
  const r=createRecordingDraft();r.warmup.aspect_ratio=aspect;
  const viewport=previewViewport(r),settings={...DEFAULT_SETTINGS,inputPosition:'weapon_right'};
  const input=projectHudPlacement(ITEMS.input,getPlacement('input',settings,{},viewport),viewport);
  const weapons=projectHudPlacement(ITEMS.weapons,getPlacement('weapons',settings,{},viewport),viewport);
  expect(weapons.y-input.y-ITEMS.input.h).toBeCloseTo(14);
});

describe('AnyHUD frame measurements', () => {
  const recording = createRecordingDraft();
  Object.assign(recording.warmup, { aspect_ratio: '4:3', resolution_width: 1440, resolution_height: 1080 });
  const view = previewViewport(recording);
  const settings = { ...DEFAULT_SETTINGS, pov: true, anyhud: true, demoPlayback: false, input: true, bottomDecoration: true };
  const input = { visible: true, placement: { x: .3735294117647059, y: 1, scale: 1 } };
  const components = { CS2InsightInputHud: input, 'bottom-decoration': { visible: false } };
  const layout = layoutToPreview({ coordinateSpace: 'viewport', components }, settings, view);
  it('measures the panel and the keyboard content before OBS stretching', () => {
    const entries = projectPreviewItems(['input', 'bottomDecoration'], settings, layout, {}, view);
    expect(inspectPreviewItem(entries, 'input', view)).toMatchObject({
      x: 538, y: 890, width: 367, height: 190, contentWidth: 327, contentHeight: 152, overlaps: [],
    });
    entries[1].visible = true;
    expect(inspectPreviewItem(entries, 'input', view).overlaps).toEqual(['bottomDecoration']);
    entries[0].visible = false;
    expect(inspectPreviewItem(entries, 'input', view).intersections).toEqual([]);
  });
  it('uses a labelled reference when the source resolution is unknown and projects scaled edges', () => {
    const draft = createRecordingDraft();
    Object.assign(draft.warmup, { aspect_ratio: '4:3', resolution_width: '', resolution_height: '' });
    const reference = previewViewport(draft);
    expect(reference).toMatchObject({ hasResolution: false, pixelWidth: 1440, pixelHeight: 1080 });
    const entries = projectPreviewItems(['input'], settings, { input: { x: 0, y: 1000, scale: .5 } }, {}, reference);
    expect(inspectPreviewItem(entries, 'input', reference)).toMatchObject({ width: 184, height: 95, y: 985 });
  });
  it('excludes transient and disabled components from overlaps', () => {
    const p = { x: 0, y: 0, scale: 1 };
    const config = { ...settings, radar: false, killfeed: true, scoreboard: true };
    const entries = projectPreviewItems(['input', 'radar', 'killfeed', 'scoreboard'], config,
      { input: p, radar: p, killfeed: p, scoreboard: p }, { kills: 0, scoreboard: false }, view);
    expect(inspectPreviewItem(entries, 'input', view).overlaps).toEqual([]);
  });
});
