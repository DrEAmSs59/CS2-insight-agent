import {describe,it,expect} from 'vitest';
import fs from 'node:fs';
import vm from 'node:vm';
import {createRecordingDraft,previewSettings} from './recordingDraft.js';
import {ITEMS,getItem,normalizePlacement} from './previewModel.js';
import {previewViewport,projectHudPlacement} from './previewViewport.js';
import {layoutToPreview,previewToLayout,ANYHUD_KEYS} from './anyHudAdapter.js';
import {normalizeAnyHudLayout} from '../../utils/anyHudLayout.js';
import {warmupUiOptsToPersisted,splitRecordWarmupConfirmPayload} from '../../utils/warmupDefaults.js';
const native=vm.runInNewContext(fs.readFileSync('../backend/app/anyhud_geometry.js','utf8')+';anyHudGeometry()');
describe('AnyHUD preview to native geometry',()=>{
 it('saves radio visibility without coordinates and preserves it through edits outside POV',()=>{
  const r=createRecordingDraft(),s=previewSettings(r,true),v=previewViewport(r);
  const saved=previewToLayout(null,{radio:{x:200,y:200,scale:1.25,hidden:true}},true,s,v);
  expect(saved.components.radio).toEqual({visible:false});
  const off={...s,pov:false};
  const preview=layoutToPreview(saved,off,v);
  expect(preview.radio).toBeUndefined();
  const next=previewToLayout(saved,preview,true,off,v);
  expect(layoutToPreview(next,s,v).radio).toMatchObject({defaultPosition:true,hidden:true});
  const persisted=warmupUiOptsToPersisted({...r.warmup,anyhud:next});
  expect(splitRecordWarmupConfirmPayload(persisted).warmupForApi.anyhud.components.radio).toEqual({visible:false});
 });
 it.each(['white','green','cyan','yellow','none'])('preserves %s crosshair through edits, save and recording requests',crosshairPreset=>{
  const r=createRecordingDraft(),s=previewSettings(r,true),v=previewViewport(r);
  const anyhud=previewToLayout({version:2,components:{},crosshairPreset},{},true,s,v);
  const persisted=warmupUiOptsToPersisted({...r.warmup,anyhud});
  const {session,warmupForApi}=splitRecordWarmupConfirmPayload(persisted);
  expect(warmupForApi.anyhud.crosshairPreset).toBe(crosshairPreset);
 });
 it('rejects an unknown crosshair preset instead of silently saving it',()=>{
  expect(()=>normalizeAnyHudLayout({version:2,components:{},crosshairPreset:'red'})).toThrow();
 });
 it.each(['16:9','16:10','4:3'].map(aspect=>['obs',aspect]))('matches %s %s before the final output transform',(engine,aspect)=>{
  const recording=createRecordingDraft();recording.warmup.aspect_ratio=aspect;
  const settings=previewSettings(recording,true), viewport=previewViewport(recording);
  for(const id of Object.keys(ITEMS).filter(id=>id!=='identity')){
   if(ITEMS[id].visibilityOnly)continue;
   const item=getItem(id,settings),p=normalizePlacement(id,{x:120,y:200,scale:1.25},settings);
   const layout=previewToLayout(null,{[id]:p},true,settings,viewport);
   const component=Object.values(layout.components)[0];
   const game=native.box(component.placement,viewport.width,viewport.height,item.w,item.h,layout.coordinateSpace);
   const preview=projectHudPlacement(item,p,viewport);
   expect(game.x).toBeCloseTo(preview.x,5);expect(game.y).toBeCloseTo(preview.y,5);
   const roundtrip=layoutToPreview(normalizeAnyHudLayout(layout),settings,viewport)[id];
   expect(roundtrip.x).toBeCloseTo(p.x,5);expect(roundtrip.y).toBeCloseTo(p.y,5);
  }
 });
 it('anchors to the edges even when live contents have a different width',()=>{
  const r=createRecordingDraft(),s=previewSettings(r,true),v=previewViewport(r);
  const p=normalizePlacement('money',{x:9999,y:9999,scale:1},s);
  const l=previewToLayout(null,{money:p},true,s,v);
  expect(l.components.HudMoney.placement).toMatchObject({x:1,y:1});
  const b=native.box(l.components.HudMoney.placement,v.width,v.height,190,75,l.coordinateSpace);
  expect(b.x+b.w).toBe(v.width);expect(b.y+b.h).toBe(v.height);
 });
 it('retains hidden and disabled layouts through save and both recording requests',()=>{
  const r=createRecordingDraft(),s=previewSettings(r,true),v=previewViewport(r);
  const anyhud=previewToLayout(null,{voice:{x:50,y:100,scale:.75,hidden:true}},false,s,v);
  const persisted=warmupUiOptsToPersisted({...r.warmup,anyhud});
  const {session,warmupForApi}=splitRecordWarmupConfirmPayload(persisted);
  expect(warmupForApi.anyhud).toEqual(anyhud);
  expect(anyhud.components.voice.visible).toBe(false);expect(anyhud.enabled).toBe(false);
 });
 it('preserves existing travel coordinates and unrelated nested components',()=>{
  const r=createRecordingDraft(),s=previewSettings(r,true),v=previewViewport(r);
  const old={version:2,defaultVisible:true,components:{radar:{placement:{x:.4,y:.2,scale:1}},'health/child':{visible:false}}};
  const out=previewToLayout(old,layoutToPreview(old,s,v),true,s,v);
  expect(out.coordinateSpace).toBe('travel');expect(out.components.radar.placement).toEqual(old.components.radar.placement);expect(out.components['health/child']).toEqual(old.components['health/child']);
 });
});


describe('grouped bottom HUD',()=>{
 it.each(['16:9','16:10','4:3'])('keeps native card and line offsets together at %s',aspect=>{
  const r=createRecordingDraft();r.povEnabled=true;r.warmup.aspect_ratio=aspect;
  const s=previewSettings(r,true),v=previewViewport(r);
  const p=normalizePlacement('bottomDecoration',{x:250,y:400,scale:1.5},s);
  const saved=previewToLayout(null,{bottomDecoration:p},true,s,v);
  const group=saved.components['bottom-decoration'];
  const bounds=projectHudPlacement(getItem('bottomDecoration',s),p,v);
  for(const [key,x,y,w] of [['hud-HA__kills',141,0,150],['jsHudHealthArmorAmmoMore.Panel.Panel.Panel',0,152,184],['jsHudHealthArmorAmmoMore.Panel.Panel:3.Panel',248,152,184],['emblem',184,120,64]]){
   const b=native.bottomDecoration(key,group.placement,v.width,v.height,saved.coordinateSpace);
   expect(b.x).toBeCloseTo(bounds.x+x*.875*p.scale);
   expect(b.y).toBeCloseTo(bounds.y+y*.875*p.scale);
   expect(b.w).toBeCloseTo(w*.875*p.scale);
  }
  expect(layoutToPreview(saved,s,v).bottomDecoration.x).toBeCloseTo(p.x);
 });
 it('migrates the card anchor into the whole group and folds the emblem into the group',()=>{
  const r=createRecordingDraft();r.povEnabled=true;
  const s=previewSettings(r,true),v=previewViewport(r);
  const old={version:2,coordinateSpace:'travel',components:{emblem:{visible:false},'hud-HA__kills':{visible:true,placement:{x:.5,y:1,scale:1}},'jsHudHealthArmorAmmoMore.Panel.Panel.Panel':{visible:false}}};
  const preview=layoutToPreview(old,s,v);
  expect(preview.bottomDecoration.x).toBeCloseTo(651);
  const saved=previewToLayout(old,preview,true,s,v);
  expect(saved.components.emblem).toBeUndefined();
  expect(saved.components['bottom-decoration'].visible).toBe(true);
  expect(saved.components['hud-HA__kills']).toBeUndefined();
  expect(saved.components['jsHudHealthArmorAmmoMore.Panel.Panel.Panel']).toBeUndefined();
 });
});
