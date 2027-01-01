import json
from pathlib import Path
import subprocess

import pytest
from pydantic import TypeAdapter, ValidationError
from app.anyhud import AnyHudLayout, bind_anyhud
from app.obs_director import RecordingWarmupExtras
from app.demo_voice_hud import VOICE_SCRIPT_PATH, read_inline_vpk
from app.panorama_resource import rewrite_panorama_data

ROOT = Path(__file__).resolve().parents[2]
LAYOUT = {"version":2,"enabled":True,"coordinateSpace":"viewport","components":{
    "radar":{"placement":{"x":.2,"y":.3,"scale":1.25}}, "voice":{"visible":False}}}

@pytest.mark.parametrize("field,value", [("x",float("nan")),("y",1.01),("scale",0.1)])
def test_invalid_coordinates_fail_before_game_start(field,value):
    layout=json.loads(json.dumps(LAYOUT));layout["components"]["radar"]["placement"][field]=value
    with pytest.raises(ValidationError):AnyHudLayout.model_validate(layout)
    with pytest.raises(ValidationError):TypeAdapter(RecordingWarmupExtras).validate_python({"anyhud":layout})

def test_settings_survive_free_queue_serialization_and_disabled_layout_is_retained():
    from app.recording.api import QueueRecordingRequest
    layout={**LAYOUT,"enabled":False}
    request=QueueRecordingRequest(requests=[{"request_id":"anyhud","request_type":"highlight","source_type":"kill",
        "demo":{"demo_path":"sample.dem","demo_filename":"sample.dem","map_name":"de_dust2",
        "tick_rate":64,"first_tick":0,"demo_end_tick":1000,"final_round":1,"final_round_start_tick":0,"final_round_end_tick":1000},
        "target_player":{"name":"Player1","steamid64":"76561198000000000"}}],warmup={"anyhud":layout})
    restored=QueueRecordingRequest.model_validate_json(request.model_dump_json())
    warmup=RecordingWarmupExtras(**restored.warmup)
    assert warmup.anyhud.components["radar"].placement.x==.2
    assert warmup.anyhud.enabled is False

@pytest.mark.parametrize("filename",["pov_voice_template.vpk","pov_advanced_playback_template.vpk"])
def test_composition_preserves_resources_and_replaces_previous_layout(filename):
    path=ROOT/"pov"/filename
    original=path.read_bytes()
    first=bind_anyhud(original,{"layout":LAYOUT})
    second=bind_anyhud(first,{"layout":{**LAYOUT,"enabled":False}})
    entries=read_inline_vpk(second);before=read_inline_vpk(original)
    assert set(entries)==set(before)
    assert all(entries[k]==v for k,v in before.items() if k!=VOICE_SCRIPT_PATH)
    blocks=[]
    rewrite_panorama_data(entries[VOICE_SCRIPT_PATH],lambda data:blocks.append(data) or data)
    code=blocks[0]
    assert code.count(b"/* INSIGHT_ANYHUD_BEGIN */")==1
    assert b'"enabled":false' in code
    assert b"AnyHudProbeControls" not in code
    assert b"openEditor" not in code
    # Parse the composed JavaScript, including minimal-controller fallbacks.
    result=subprocess.run(["node","-e","const vm=require('vm');new vm.Script(require('fs').readFileSync(0,'utf8'));"],input=code,capture_output=True)
    assert result.returncode==0,result.stderr.decode()

def test_previous_two_component_presets_remain_loadable():
    old={"version":1,"hideOthers":True,"radar":{"x":0,"y":1,"scale":1},"killfeed":{"x":1,"y":0,"scale":.5}}
    new=AnyHudLayout.model_validate(old)
    assert new.coordinateSpace=="travel" and new.defaultVisible is False
    assert new.components["radar"].placement.y==1


def test_controller_only_obs_package_accepts_layout_without_pov_hud():
    from app.demo_voice_hud import build_recording_controller_vpk
    package=build_recording_controller_vpk(ROOT/"pov/pov_voice_template.vpk",
        recording_control={"session_id":"anyhud_test","segments":[{"operation_id":"segment_1","start_tick":64,"end_tick":128,"target_xuid":"76561198000000000","target_slot":1}]})
    entries=read_inline_vpk(bind_anyhud(package.vpk_bytes,{"layout":LAYOUT}))
    blocks=[]
    rewrite_panorama_data(entries[VOICE_SCRIPT_PATH],lambda data:blocks.append(data) or data)
    code=blocks[0]
    assert b"typeof hudRootPanel" in code
    result=subprocess.run(["node","-e","new (require('vm').Script)(require('fs').readFileSync(0,'utf8'));"],input=code,capture_output=True)
    assert result.returncode==0,result.stderr.decode()


def test_hidden_keyboard_stays_invisible_when_input_loop_shows_or_rebuilds_panel():
    script = r'''
const vm=require('vm'), fs=require('fs'), assert=require('assert');
const addon=['anyhud_geometry.js','anyhud_panorama.js'].map(name=>fs.readFileSync('backend/app/'+name,'utf8')).join('\n');
for(const [enabled,visible,defaultVisible,hidden] of [
  [true,false,true,true], [true,undefined,false,true], [false,false,true,false],
  [true,true,false,false], [true,undefined,true,false]
]){
  const layout={enabled,defaultVisible,components:{CS2InsightInputHud:{visible}}};
  const context={anyConfig:{layout},$:{Schedule(){}},ensureInputHud:()=>context.panel};
  vm.createContext(context);vm.runInContext(addon,context);
  for(let i=0;i<2;i++){
    context.panel={IsValid:()=>true,style:{opacity:'0.92'}};
    const panel=context.ensureInputHud();
    panel.visible=true; // external presentation on
    assert.strictEqual(panel,context.panel);
    assert.equal(panel.style.opacity,hidden?'0':'0.92');
    panel.style.opacity='0.92';
    assert.equal(context.ensureInputHud().style.opacity,hidden?'0':'0.92');
  }
}
'''
    result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True)
    assert result.returncode == 0, result.stderr.decode()


def test_stats_keep_their_measured_layout_when_health_moves():
    # Reproduce the template's repeated native-anchor layout calls without CS2.
    script = r'''
const vm=require('vm'), fs=require('fs'), assert=require('assert');
const context={anyConfig:{layout:{enabled:true,components:{health:{placement:{x:.3,y:.5,scale:1.25}}}}},
  $:{Schedule(){}}, calls:0, positioned:false,
  combatStatsHud:{IsValid:()=>true},
  combatStatsPresentationEnabled:()=>true, advancedPovVisualsActive:()=>true};
vm.createContext(context);
vm.runInContext('function positionCombatStatsHud(){calls++;return positioned;}',context);
vm.runInContext(fs.readFileSync('backend/app/anyhud_geometry.js','utf8')+
  fs.readFileSync('backend/app/anyhud_panorama.js','utf8'),context);
assert.equal(context.positionCombatStatsHud(),false);
context.positioned=true;
assert.equal(context.positionCombatStatsHud(),true);
assert.equal(context.calls,2);
// The health anchor moves each frame; statistics keep their independent box.
assert.equal(context.positionCombatStatsHud(),true);
assert.equal(context.calls,2);
// A rebuilt native panel must measure its new stock layout again.
context.combatStatsHud={IsValid:()=>true};
context.positionCombatStatsHud();assert.equal(context.calls,3);
context.advancedPovVisualsActive=()=>false;
context.positionCombatStatsHud();assert.equal(context.calls,4);
'''
    result=subprocess.run(['node','-e',script],cwd=ROOT,capture_output=True)
    assert result.returncode==0,result.stderr.decode()


def test_unedited_native_hint_keeps_its_stylesheet_animation():
    # Native hint panels collapse via stylesheet transforms, which the inline
    # style getter does not expose. Resizing an ancestor must not uncollapse it.
    script = r'''
const vm=require('vm'),fs=require('fs'),assert=require('assert');
const context={anyConfig:{layout:{enabled:true,defaultVisible:true,components:{}}},
  $:{Schedule(){}},protectedPanel:()=>false};
vm.createContext(context);
vm.runInContext(fs.readFileSync('backend/app/anyhud_geometry.js','utf8')+
  fs.readFileSync('backend/app/anyhud_panorama.js','utf8'),context);
vm.runInContext(`
root={actuallayoutwidth:1440,actuallayoutheight:1080};lastSize='1440x1080';
const host={IsValid:()=>true,GetParent:()=>root};
const hint={IsValid:()=>true,GetParent:()=>host,style:{},actualuiscale_x:1,
  actuallayoutwidth:300,actuallayoutheight:40,GetPositionWithinWindow:()=>({x:570,y:716})};
const emblem={...hint,style:{},GetPositionWithinWindow:()=>({x:570,y:1000})};
inventory={items:new Map([['CSGOHudHintText',{key:'CSGOHudHintText',panel:hint,parent:''}],
  ['emblem',{key:'emblem',panel:emblem,parent:''}]])};
paintHosts.set(host,{});nativeBounds.set(hint,{rect:{x:720,y:716,w:300,h:40}});
nativeBounds.set(emblem,{rect:{x:720,y:1000,w:300,h:40}});
arrange();globalThis.hintResult=hint.style;globalThis.emblemResult=emblem.style;
`,context);
assert.equal(context.hintResult.transform,undefined);
assert.equal(context.hintResult.transitionDuration,undefined);
assert.equal(context.hintResult.opacity,undefined);
assert.match(context.emblemResult.transform,/translate3d\(150\.00px/);
'''
    result=subprocess.run(['node','-e',script],cwd=ROOT,capture_output=True)
    assert result.returncode==0,result.stderr.decode()


def test_bottom_decorations_keep_native_geometry_and_hidden_emblem_does_not_expand_host():
    script = r'''
const vm=require('vm'),fs=require('fs'),assert=require('assert');
const context={anyConfig:{layout:{enabled:true,defaultVisible:true,components:{emblem:{visible:false,placement:{x:.5,y:.98,scale:1}}}}},
  $:{Schedule(){}},protectedPanel:()=>false};
vm.createContext(context);
vm.runInContext(fs.readFileSync('backend/app/anyhud_geometry.js','utf8')+
  fs.readFileSync('backend/app/anyhud_panorama.js','utf8'),context);
vm.runInContext(`
root={actuallayoutwidth:1920,actuallayoutheight:1080};lastSize='1920x1080';
const host={IsValid:()=>true,GetParent:()=>root};
const panel=(x,y,w,h)=>({IsValid:()=>true,GetParent:()=>host,style:{},ClearPropertyFromCode(k){delete this.style[k];},actualuiscale_x:1,actualuiscale_y:1,
 actuallayoutwidth:w,actuallayoutheight:h,GetPositionWithinWindow:()=>({x,y})});
const emblem=panel(928,996,64,64);
inventory={items:new Map([['emblem',{key:'emblem',panel:emblem,parent:''}]])};
arrange();
if(emblem.style.opacity!=='0'||emblem.style.transform!==undefined||paintHosts.size!==0)throw Error('hide expanded native host');
// Simulate a shared paint host expanded by a moved health component. The bar
// now fills a wider parent and both bar/cards were displaced by native flow.
const left=panel(400,1045,520,1),right=panel(1000,1045,300,1),cards=panel(885,1010,150,300);
const samples=[['jsHudHealthArmorAmmoMore.Panel.Panel.Panel',left,{x:744,y:1028,w:184,h:1}],
 ['jsHudHealthArmorAmmoMore.Panel.Panel:3.Panel',right,{x:992,y:1028,w:184,h:1}],
 ['hud-HA__kills',cards,{x:885,y:876,w:150,h:300}]];
inventory={items:new Map(samples.map(([key,panel])=>[key,{key,panel,parent:''}]))};
paintHosts.set(host,{});
samples.forEach(([,p,rect])=>nativeBounds.set(p,{rect}));
arrange();
globalThis.result=samples.map(([key,p])=>({key,style:p.style}));
globalThis.cardsSize=baseSize({key:'hud-HA__kills'},null,1920,1080,1);
`,context);
const [left,right,cards]=context.result;
assert.equal(left.style.width,'184px');assert.equal(right.style.width,'184px');
assert.match(left.style.transform,/translate3d\(344\.00px,-17\.00px/);
assert.match(right.style.transform,/translate3d\(-8\.00px,-17\.00px/);
assert.match(cards.style.transform,/translate3d\(0\.00px,-134\.00px/);
assert.equal(cards.style.height,'300px');assert.equal(context.cardsSize[1],204);
'''
    result=subprocess.run(['node','-e',script],cwd=ROOT,capture_output=True)
    assert result.returncode==0,result.stderr.decode()


def test_pov_radio_and_chat_are_filtered_independently_before_the_shared_history_fills():
    script = r'''
const vm=require('vm'),fs=require('fs'),assert=require('assert');
const source=['geometry','components','panorama'].map(name=>
    fs.readFileSync('backend/app/anyhud_'+name+'.js','utf8')).join('\n');
function run(components,enabled=true,advancedPlayback=null){
    const radioTrack={
        events:[0,1,2,3,4,5,6,7].map(kind=>({type:'radio',kind})),
        messages:[{type:'chat',message:'Flashbang!'},{type:'server'},{type:'chat',teamOnly:true}]
    };
    const killFeedbackEvents=[{reward:300}];
    vm.runInNewContext(source,{radioTrack,killFeedbackEvents,advancedPlayback,
        anyConfig:{layout:{components,enabled,defaultVisible:true}},$:{Schedule(){}}});
    assert.deepEqual(killFeedbackEvents,[{reward:300}]);
    return [radioTrack.events.length,Array.from(radioTrack.messages,e=>e.type)];
}
const off={visible:false},all=[8,['chat','server','chat']];
assert.deepEqual(run({}),all);
assert.deepEqual(run({radio:off}),[0,all[1]]);
assert.deepEqual(run({chat:off}),[8,['server']]);
assert.deepEqual(run({radio:off,chat:off}),[0,['server']]);
assert.deepEqual(run({radio:off,chat:off},false),all);
assert.deepEqual(run({radio:off,chat:off},true,{}),all);
const context={anyConfig:{layout:{defaultVisible:false,components:{radio:{visible:true}}}},
    radioTrack:{events:[{type:'radio'}],messages:[]},advancedPovVisualsActive:()=>true,$:{Schedule(){}}};
vm.createContext(context);
vm.runInContext(source,context);
vm.runInContext(`
root={actuallayoutwidth:1920,actuallayoutheight:1080};
const status={IsValid:()=>true,GetParent:()=>root,style:{},actuallayoutwidth:0,actuallayoutheight:0};
inventory={items:new Map([["Status",{key:"Status",panel:status,parent:""}]])};
arrange();
globalThis.statusOpacity=status.style.opacity;
`,context);
assert.equal(context.statusOpacity,undefined);
assert.equal(context.radioTrack.events.length,1);
'''
    result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True)
    assert result.returncode == 0, result.stderr.decode()


NATIVE_BOTTOM_HUD = r'''
const vm=require('vm'), fs=require('fs'), assert=require('assert');
const context={assert,anyConfig:{layout:{enabled:true,defaultVisible:true,
    components:{}}}, $:{Schedule(){}}};
vm.createContext(context);
for(const file of ['geometry','components','panorama']){
    vm.runInContext(fs.readFileSync('backend/app/anyhud_'+file+'.js','utf8'),context);
}
vm.runInContext(`
function panel(id,parent,type="Panel"){
    const p={id,paneltype:type,style:{},children:[],IsValid:()=>true,GetParent:()=>parent,
        Children(){return this.children;},hittest:true,hittestchildren:true,
        FindChildTraverse(key){
            for(const child of this.children){
                const hit=child.id===key ? child : child.FindChildTraverse(key);
                if(hit)return hit;
            }
        },
        ClearPropertyFromCode(k){delete this.style[k];},
        actuallayoutwidth:460,actuallayoutheight:72,actualuiscale_x:1,actualuiscale_y:1,
        GetPositionWithinWindow:()=>({x:730,y:992})};
    if(parent)parent.children.push(p);
    return p;
}
root=panel("root");root.actuallayoutwidth=1920;root.actuallayoutheight=1080;
const center=panel("jsHudHealthArmorAmmoMore",panel("Hud",root),"CSGOHudHealthAmmoCenter");
'''


def test_hidden_card_suppresses_both_kill_particles_without_hiding_other_hud():
    script = NATIVE_BOTTOM_HUD + r'''
const card=panel("hud-HA__kills",center);
const normal=panel("hud-HA__kills--fx",center,"ParticleScenePanel");
const special=panel("hud-HA__Specialkills--fx",center,"ParticleScenePanel");
const health=panel("",center);panel("hud-HA-main",health);
const ammo=panel("hud-WPN-main",center);
const notices=panel("HudDeathNotice",root.FindChildTraverse("Hud"));
const input=panel("CS2InsightInputHud",root);
const other=panel("HudHighlightClip",center);
normal.style.opacity="0.7";
special.style.visibility="visible";
refresh();arrange();
assert.equal(normal.style.opacity,"0.7");
assert.equal(special.style.visibility,"visible");
layout.components["bottom-decoration"]={visible:false,placement:{x:.4,y:.8,scale:1}};
arrange();
assert.equal(card.style.opacity,"0");
for(const fx of [normal,special]){
    assert.equal(fx.style.visibility,"collapse");
    assert.equal(fx.style.opacity,"0");
    fx.style.visibility="visible";fx.style.opacity="1";
}
arrange();
for(const fx of [normal,special]){
    assert.equal(fx.style.visibility,"collapse");
    assert.equal(fx.style.opacity,"0");
}
for(const p of [center,health,ammo,notices,input,other]){
    assert.equal(p.style.visibility,undefined);
    assert.equal(p.style.opacity,undefined);
}
layout.components["bottom-decoration"].visible=true;
arrange();
assert.equal(normal.style.visibility,undefined);
assert.equal(normal.style.opacity,"0.7");
assert.equal(special.style.visibility,"visible");
assert.equal(special.style.opacity,undefined);
assert.equal(normal.style.transform,undefined);
assert.equal(special.style.transform,undefined);
layout.components={"hud-HA__kills":{visible:false}};
center.children.splice(center.children.indexOf(special),1);
special.IsValid=()=>false;
const replacement=panel("hud-HA__Specialkills--fx",center,"ParticleScenePanel");
arrange();
assert.equal(replacement.style.visibility,"collapse");
assert.equal(normal.style.visibility,"collapse");
refresh();arrange();
assert.equal(replacement.style.visibility,"collapse");
`,context);
'''
    result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True)
    assert result.returncode == 0, result.stderr.decode()


def test_hidden_spectator_plate_survives_native_refresh_and_releases_its_styles():
    script = NATIVE_BOTTOM_HUD + r'''
layout.components.spectator={visible:false};
const plate=panel("jsHudSpecplayer__Bg",center);
const weaponName=panel("WeaponName",plate);
const ammo=panel("",center);panel("hud-WPN-main",ammo);
refresh();arrange();
assert.equal(plate.style.visibility,"collapse");
assert.equal(weaponName.style.visibility,"collapse");
assert.equal(ammo.style.visibility,undefined);
assert.equal(center.style.visibility,undefined);
plate.style.visibility="visible";
plate.style.opacity="1";
arrange();
assert.equal(plate.style.visibility,"collapse");
layout.components.spectator.visible=true;
arrange();
assert.equal(plate.style.visibility,undefined);
assert.equal(weaponName.style.visibility,undefined);
assert.equal(plate.hittest,true);
layout.components={spectator:{visible:false},health:{visible:false},ammo:{visible:false},
                   'bottom-decoration':{visible:false}};
arrange();
assert.equal(center.style.visibility,"collapse");
layout.components.ammo.visible=true;
arrange();
assert.equal(center.style.visibility,undefined);
assert.equal(ammo.style.opacity,undefined);
assert.equal(plate.style.visibility,"collapse");
layout.components={};layout.defaultVisible=false;
arrange();
assert.equal(plate.style.visibility,"collapse");
assert.equal(center.style.visibility,"collapse");
layout.components["spectator/WeaponName"]={visible:true};
refresh();arrange();
assert.equal(center.style.visibility,undefined);
assert.equal(plate.style.visibility,undefined);
assert.equal(weaponName.style.visibility,undefined);
`,context);
'''
    result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True)
    assert result.returncode == 0, result.stderr.decode()


def test_bottom_group_translates_and_hides_cards_lines_and_emblem():
    script = r'''
const vm=require('vm'),fs=require('fs'),assert=require('assert');
const context={anyConfig:{layout:{enabled:true,coordinateSpace:'viewport',defaultVisible:true,
 components:{'bottom-decoration':{visible:true,placement:{x:100/1920,y:200/1080,scale:1}}}}},
 $:{Schedule(){}},protectedPanel:()=>true};
vm.createContext(context);
vm.runInContext(fs.readFileSync('backend/app/anyhud_geometry.js','utf8')+fs.readFileSync('backend/app/anyhud_panorama.js','utf8'),context);
vm.runInContext(`
root={actuallayoutwidth:1920,actuallayoutheight:1080};lastSize='1920x1080';
const panel=(x,y,w,h)=>({IsValid:()=>true,GetParent:()=>root,style:{},actualuiscale_x:1,actualuiscale_y:1,
 actuallayoutwidth:w,actuallayoutheight:h,GetPositionWithinWindow:()=>({x,y}),ClearPropertyFromCode(k){delete this.style[k];}});
const samples=[['hud-HA__kills',panel(885,876,150,300)],
 ['jsHudHealthArmorAmmoMore.Panel.Panel.Panel',panel(744,1028,184,1)],
 ['jsHudHealthArmorAmmoMore.Panel.Panel:3.Panel',panel(992,1028,184,1)],['emblem',panel(928,996,64,64)]];
inventory={items:new Map(samples.map(([key,panel])=>[key,{key,panel,parent:''}]))};
arrange();globalThis.positions=samples.map(([,p])=>p.style.transform);
layout.components['bottom-decoration'].visible=false;
arrange();globalThis.hidden=samples.map(([,p])=>p.style.opacity);
`,context);
for(const transform of context.positions)assert.match(transform,/translate3d\(-644\.00px,-676\.00px/);
for(const opacity of context.hidden)assert.equal(opacity,'0');
'''
    result=subprocess.run(['node','-e',script],cwd=ROOT,capture_output=True)
    assert result.returncode==0,result.stderr.decode()
