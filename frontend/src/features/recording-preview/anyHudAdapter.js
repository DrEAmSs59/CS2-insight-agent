import { projectHudPlacement } from './previewViewport.js';
import { ITEMS, getItem, getDefaultPlacement } from './previewModel.js';
export const ANYHUD_KEYS = {radar:'radar',topbar:'topbar',killfeed:'killfeed',money:'HudMoney',health:'health',ammo:'ammo',weapons:'weapons',identity:'emblem',bottomDecoration:'bottom-decoration',chat:'chat',radio:'radio',voice:'voice',input:'CS2InsightInputHud',scoreboard:'Scoreboard'};
const keyFor = (id, settings) => id === 'identity' && !settings.pov ? 'spectator' : ANYHUD_KEYS[id];
const LEGACY_BOTTOM = [
  ['hud-HA__kills',131.25,178.5,123.375,0],
  ['jsHudHealthArmorAmmoMore.Panel.Panel.Panel',161,.875,0,133],
  ['jsHudHealthArmorAmmoMore.Panel.Panel:3.Panel',161,.875,217,133],
  ['emblem',56,56,161,105],
];
// Fold the briefly exposed separate controls into one saved group. Prefer the
// card's position; a group removes independent line/emblem offsets.
function groupedLayout(layout, viewport) {
  if (!layout) return layout;
  const components={...layout.components};
  const old=LEGACY_BOTTOM.filter(([key])=>components[key]);
  if (!old.length) return layout;
  if (!components['bottom-decoration']) {
    const part=old.find(([key])=>components[key].placement) || old[0];
    const p=components[part[0]].placement;
    const entry={visible:!old.every(([key])=>components[key].visible===false)};
    if(p){
      const screen=layout.coordinateSpace==='viewport';
      const scale=p.scale, gw=378*scale, gh=178.5*scale;
      const x=Math.max(0,Math.min(viewport.width-gw,p.x*(screen?viewport.width:viewport.width-part[1]*scale)-part[3]*scale));
      const y=Math.max(0,Math.min(viewport.height-gh,p.y*(screen?viewport.height:viewport.height-part[2]*scale)-part[4]*scale));
      entry.placement={x:x/Math.max(1,screen?viewport.width:viewport.width-gw),y:y/Math.max(1,screen?viewport.height:viewport.height-gh),scale};
    }
    components['bottom-decoration']=entry;
  }
  old.forEach(([key])=>delete components[key]);
  return {...layout,components};
}
export function layoutToPreview(layout, settings, viewport) {
  layout=groupedLayout(layout,viewport);
  const result = {};
  for (const id of Object.keys(ITEMS)) {
    if ((settings.pov && id === 'identity') || (!settings.pov && id === 'radio')) continue;
    const entry = layout?.components?.[keyFor(id, settings)];
    if (!entry) { if (layout?.defaultVisible === false) result[id]={...getDefaultPlacement(id,settings,viewport),defaultPosition:true,hidden:true}; continue; }
    const item = getItem(id, settings), p = item.visibilityOnly ? null : entry.placement;
    const local=p && layout.coordinateSpace==='viewport' ? {
      x:p.x*viewport.width * (1680-item.w*p.scale)/Math.max(1,viewport.width-item.w*p.scale),
      y:p.y*viewport.height * (1050-item.h*p.scale)/Math.max(1,viewport.height-item.h*p.scale),scale:p.scale,
    } : null;
    result[id] = { ...(local || (p ? { x: p.x * (1680 - item.w*p.scale), y: p.y * (1050 - item.h*p.scale), scale: p.scale } : {...getDefaultPlacement(id,settings,viewport),defaultPosition:true})), hidden: entry.visible === false };
  }
  return result;
}
export function previewToLayout(previous, placements, enabled, settings, viewport) {
  previous=groupedLayout(previous,viewport);
  const components = {...previous?.components};
  const coordinateSpace=previous ? previous.coordinateSpace || 'travel' : 'viewport';
  for (const id of Object.keys(ITEMS)) {
    if ((settings.pov && id === 'identity') || (!settings.pov && id === 'radio')) continue;
    const key = keyFor(id, settings), p = placements[id], item = getItem(id, settings);
    if (!p) { delete components[key]; continue; }
    if (item.visibilityOnly || p.defaultPosition) { components[key]={visible:!p.hidden}; continue; }
    const projected=projectHudPlacement(item,p,viewport);
    const fraction=(n,total)=>Math.max(0,Math.min(1,total>0?n/total:0));
    components[key] = {visible:!p.hidden,placement:coordinateSpace==='viewport' ? {x:projected.x >= viewport.width-item.w*projected.scale-.5 ? 1 : fraction(projected.x,viewport.width),y:projected.y >= viewport.height-item.h*projected.scale-.5 ? 1 : fraction(projected.y,viewport.height),scale:p.scale} : {x:fraction(p.x,1680-item.w*p.scale),y:fraction(p.y,1050-item.h*p.scale),scale:p.scale}};
  }
  return {version:2,coordinateSpace,enabled,defaultVisible:previous?.defaultVisible!==false,components,
    ...(previous?.crosshairPreset != null ? {crosshairPreset:previous.crosshairPreset} : {})};
}
