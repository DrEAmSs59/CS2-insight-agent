import { projectHudPlacement } from './previewViewport.js';
import { ITEMS, getItem } from './previewModel.js';
export const ANYHUD_KEYS = {radar:'radar',topbar:'topbar',killfeed:'killfeed',money:'HudMoney',health:'health',ammo:'ammo',weapons:'weapons',identity:'emblem',chat:'chat',voice:'voice',input:'CS2InsightInputHud',scoreboard:'Scoreboard'};
const keyFor = (id, settings) => id === 'identity' && !settings.pov ? 'spectator' : ANYHUD_KEYS[id];
export function layoutToPreview(layout, settings, viewport) {
  const result = {};
  for (const id of Object.keys(ITEMS)) {
    const entry = layout?.components?.[keyFor(id, settings)];
    if (!entry) { if (layout?.defaultVisible === false) { const item=getItem(id,settings);result[id]={x:item.x,y:item.y,scale:1,hidden:true}; } continue; }
    const item = getItem(id, settings), p = entry.placement;
    const local=p && layout.coordinateSpace==='viewport' ? {
      x:p.x*viewport.width * (1680-item.w*p.scale)/Math.max(1,viewport.width-item.w*p.scale),
      y:p.y*viewport.height * (1050-item.h*p.scale)/Math.max(1,viewport.height-item.h*p.scale),scale:p.scale,
    } : null;
    result[id] = { ...(local || (p ? { x: p.x * (1680 - item.w*p.scale), y: p.y * (1050 - item.h*p.scale), scale: p.scale } : {x:item.x,y:item.y,scale:1})), hidden: entry.visible === false };
  }
  return result;
}
export function previewToLayout(previous, placements, enabled, settings, viewport) {
  const components = {...previous?.components};
  const coordinateSpace=previous ? previous.coordinateSpace || 'travel' : 'viewport';
  for (const id of Object.keys(ITEMS)) {
    const key = keyFor(id, settings), p = placements[id], item = getItem(id, settings);
    if (!p) { delete components[key]; continue; }
    const projected=projectHudPlacement(item,p,viewport);
    const fraction=(n,total)=>Math.max(0,Math.min(1,total>0?n/total:0));
    components[key] = {visible:!p.hidden,placement:coordinateSpace==='viewport' ? {x:projected.x >= viewport.width-item.w*projected.scale-.5 ? 1 : fraction(projected.x,viewport.width),y:projected.y >= viewport.height-item.h*projected.scale-.5 ? 1 : fraction(projected.y,viewport.height),scale:p.scale} : {x:fraction(p.x,1680-item.w*p.scale),y:fraction(p.y,1050-item.h*p.scale),scale:p.scale}};
  }
  return {version:2,coordinateSpace,enabled,defaultVisible:previous?.defaultVisible!==false,components,
    ...(previous?.crosshairPreset != null ? {crosshairPreset:previous.crosshairPreset} : {})};
}
