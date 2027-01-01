// App-owned recording layout; composed into each temporary OBS/HLAE VPK.
const geo = anyHudGeometry();
const initialLayout = () => ({version:2, defaultVisible:true, components:{}});
let layout = anyConfig.layout || initialLayout(), active = layout.enabled !== false;
let root;
let inventory, nextScan=0, lastSize="";
const motion=new Map(), paintHosts=new Map(), nativeBounds=new Map(), changed=new Map();
const placedGroups=new Map();
// Native decorative siblings also depend on the health/ammo parent's size.
// These exact inventory paths are shared with the advanced-playback editor.
const bottomDecorations=new Set(["hud-HA__kills","emblem",
    "jsHudHealthArmorAmmoMore.Panel.Panel.Panel",
    "jsHudHealthArmorAmmoMore.Panel.Panel:3.Panel"]);
let wanted=new Map(), boxes=new Map();
const setting = key => Object.prototype.hasOwnProperty.call(layout.components,key) ? layout.components[key] : {};
const valid = p => p && p.IsValid();
// POV radio, player chat, server notices and rewards share recycled rows.
// Filter the decoded recording timeline once, before the visible-row cutoff.
// Scene recordings can switch into POV after the script is initialized.
const povMessages=active && typeof radioTrack!=="undefined" && radioTrack
    && (typeof advancedPlayback==="undefined" || !advancedPlayback);
if(povMessages){
    if(!visibleItem("radio"))radioTrack.events=[];
    if(!visibleItem("chat") && Array.isArray(radioTrack.messages)){
        radioTrack.messages=radioTrack.messages.filter(event=>event.type!=="chat");
    }
}
// The input loop may set panel.visible on every tick, before the inventory
// scan or while another HUD is waiting for its first measurement. Suppress
// only the visual layer, leaving input sounds and TAB mirroring intact.
if(active && !visibleItem("CS2InsightInputHud") && typeof ensureInputHud==="function"){
    const stockInputHud=ensureInputHud;
    ensureInputHud=function(){
        const panel=stockInputHud();
        if(valid(panel) && parseFloat(panel.style.opacity)!==0)panel.style.opacity="0";
        return panel;
    };
}
// The shared statistics layer normally follows native health/ammo positions.
// AnyHUD edits those independently: retain its measured stock layout before
// moving the anchors, otherwise its additive parent can clip it off-screen.
let combatLayoutPanel=null, combatLayoutReady=false;
const separatesCombatAnchors=active && ["health","ammo","CS2InsightInputHud","CS2InsightCombatStatsHud"]
    .some(key=>!!setting(key).placement);
function holdsCombatLayout() {
    return separatesCombatAnchors && typeof combatStatsPresentationEnabled==="function"
        && combatStatsPresentationEnabled() && typeof advancedPovVisualsActive==="function"
        && advancedPovVisualsActive();
}
if(separatesCombatAnchors && typeof positionCombatStatsHud==="function") {
    const stockCombatLayout=positionCombatStatsHud;
    positionCombatStatsHud=function(mount) {
        if(!holdsCombatLayout())return stockCombatLayout(mount);
        if(combatLayoutPanel!==combatStatsHud || !valid(combatLayoutPanel))combatLayoutReady=false;
        if(combatLayoutReady)return true;
        const ready=stockCombatLayout(mount);
        if(ready){combatLayoutPanel=combatStatsHud;combatLayoutReady=true;}
        return ready;
    };
}
function own(p,key,value) {
    if(!valid(p))return;
    let original=changed.get(p);
    if(!original){original=new Map();changed.set(p,original);}
    const field=(key==="hittest"||key==="hittestchildren")?p:p.style;
    if(!original.has(key))original.set(key,{before:field[key],value:undefined});
    const entry=original.get(key);
    if(entry.value!==value || (key==="visibility" && field[key]!==value)
        || (key==="opacity" && value==="0" && parseFloat(field[key])!==0)){
        field[key]=value;entry.value=value;
    }
    let props=wanted.get(p);
    if(!props){props=new Set();wanted.set(p,props);}
    props.add(key);
}
function styles(p,props){Object.keys(props).forEach(k=>own(p,k,props[k]));}
function releaseUnused(){
    changed.forEach((props,p)=>{
        if(!valid(p)){changed.delete(p);return;}
        props.forEach((entry,k)=>{
            if(wanted.has(p)&&wanted.get(p).has(k))return;
            if(k==="hittest"||k==="hittestchildren")p[k]=entry.before;
            else if(entry.before!=null && entry.before!=="")p.style[k]=entry.before;
            else p.ClearPropertyFromCode(k.replace(/[A-Z]/g,c=>"-"+c.toLowerCase()));
            props.delete(k);
        });
        if(!props.size)changed.delete(p);
    });
}
function resetStyles(){wanted=new Map();releaseUnused();motion.clear();paintHosts.clear();nativeBounds.clear();}
function refresh(){
    inventory=hudInventory(root,layout,"");
    motion.forEach((m,key)=>{const item=inventory.items.get(key);if(!item||m.panel!==item.panel)motion.delete(key);});
    nextScan=Date.now()+350;
}
function readRect(p) {
    if(!valid(p)||p.actuallayoutwidth<=0||p.actuallayoutheight<=0)return null;
    const pos=p.GetPositionWithinWindow();
    if(!Number.isFinite(pos.x)||!Number.isFinite(pos.y)||Math.abs(pos.x)>1e6||Math.abs(pos.y)>1e6)return null;
    return {x:pos.x,y:pos.y,w:p.actuallayoutwidth,h:p.actuallayoutheight};
}
// The team counter's owner fills the screen. Its three content columns form
// the draggable bounds; retain their native ownership and internal spacing.
function componentRect(item) {
    const p=item.panel;
    if(!["topbar","voice","chat"].includes(item.key))return readRect(p);
    const zoom=motion.has(item.key)?motion.get(item.key).zoom:1;
    const children=item.key==="topbar" ? ["TeamLargeCT","TeamLargeT","ScoreAndTimeAndBomb","TeamAll"].map(id=>p.FindChildTraverse(id)) : p.Children();
    const rects=children.filter(q=>valid(q) && q.visible && q.style.opacity!=="0" && q.style.opacity!=="0.000")
        .map(readRect).filter(Boolean);
    if(!rects.length)return readRect(p);
    const x=Math.min(...rects.map(r=>r.x)),y=Math.min(...rects.map(r=>r.y));
    return {x:x,y:y,w:(Math.max(...rects.map(r=>r.x+r.w*zoom))-x)/zoom,
        h:(Math.max(...rects.map(r=>r.y+r.h*zoom))-y)/zoom};
}
function visibleItem(key){
    for(let k=key;k;){
        const flag=setting(k).visible;if(typeof flag==="boolean")return flag;
        const slash=k.lastIndexOf("/");k=slash<0?"":k.slice(0,slash);
    }
    return layout.defaultVisible!==false;
}
function baseSize(item,rect,W,H,inherited){
    // The native card animation canvas extends below the screen (150x300 at
    // y=876 in 1080p). Map its visible 150x204 footprint, not the clipped tail.
    if(item.key==="hud-HA__kills")return [150*H/1080,204*H/1080];
    if(item.key==="killfeed")return [474*H/1080,174*H/1080];
    return rect ? [rect.w*inherited,rect.h*inherited] : [150*H/1080,42*H/1080];
}
// Native HUD parents clip their descendants to their paint surface even with
// overflow:noclip. Grow the surface while keeping its original content box and
// flow footprint. This preserves native ownership and the siblings' anchors.
function allowTravel(p) {
    const W=root.actuallayoutwidth,H=root.actuallayoutheight;
    for(let parent=p.GetParent();parent && parent!==root;parent=parent.GetParent()){
        if(protectedPanel(parent))break;
        own(parent,"overflow","noclip");
        let host=paintHosts.get(parent);
        const group=placedGroups.get(parent);
        if(!host || (group && (host.x!==group.x || host.y!==group.y || host.scale!==group.totalScale))){
            const baseline=nativeBounds.get(parent);
            const r=host?host.rect:baseline?baseline.rect:readRect(parent);
            if(!r || (!group && r.w>=W-1 && r.h>=H-1 && Math.abs(r.x)<1 && Math.abs(r.y)<1))continue;
            const ui=parent.actualuiscale_x;
            if(!ui)continue;
            // Use the placed group's screen position and scale. A small group on
            // the left must still be able to paint a child at the far right.
            const x=group?group.x:r.x,y=group?group.y:r.y,scale=group?group.totalScale:1;
            const sides=[y/scale,(W-x)/scale-r.w,(H-y)/scale-r.h,x/scale].map(v=>v/ui);
            const css=value=>value.map(n=>n.toFixed(2)+"px").join(" ");
            host={rect:r,x:x,y:y,scale:scale,css:{width:(W/ui/scale)+"px",height:(H/ui/scale)+"px",padding:css(sides.map(v=>Math.max(0,v))),
                  margin:css(sides.map(v=>-v))}};
            paintHosts.set(parent,host);
        }
        styles(parent,host.css);
    }
}
function moveNative(item,anchor,rect,b,inherited,travel) {
    const p=item.panel;
    const zoom=b.w/(rect.w*inherited);
    let m=motion.get(item.key);
    if(!m || m.panel!==p){
        m={panel:p,x:0,y:0,base:p.style.transform,zoom:1};motion.set(item.key,m);
    }
    // GetPositionWithinWindow includes transforms; actuallayoutwidth does not.
    // CS2 scales the translation in translate3d(...) scale3d(...) as well.
    const unit=p.actualuiscale_x*inherited*zoom;
    if(!Number.isFinite(unit)||unit<=0)return;
    if(Math.abs(zoom-m.zoom)<.001) {
        if(Math.abs(b.x-rect.x)>.8)m.x+=(b.x-rect.x)/unit;
        if(Math.abs(b.y-rect.y)>.8)m.y+=(b.y-rect.y)/unit;
    }else{
        m.x*=m.zoom/zoom;m.y*=m.zoom/zoom;
    }
    m.zoom=zoom;
    if(travel)allowTravel(p);
    // Team avatar slots animate transform by default. Sampling their in-flight
    // transition as a new drag origin would continuously overshoot the cursor.
    styles(p,{transitionDuration:"0s",transformOrigin:"0% 0%",transform:"translate3d("+m.x.toFixed(2)+"px,"+m.y.toFixed(2)+"px,0px) scale3d("+zoom+","+zoom+",1)"+(m.base && m.base!=="none"?" "+m.base:"")});
    if(anchor!==p && item.key==="radar"){
        const location=p.FindChildTraverse("DashboardLabel");if(location)own(location,"opacity","0");
    }
}
function moveFeed(item,b,W,H) {
    const p=item.panel,rows=p.FindChildTraverse("VisibleNotices");if(!rows)return;
    const parent=p.GetParent(),ui=parent.actualuiscale_x, zoom=b.w/(474*H/1080);
    styles(parent,{width:"100%",height:"100%",margin:"0px"});
    styles(p,{ignoreParentFlow:"true",horizontalAlign:"left",verticalAlign:"top",margin:"0px",
        position:b.x/ui+"px "+b.y/ui+"px 0px",width:b.w/zoom/ui+"px",height:b.h/zoom/ui+"px",
        transformOrigin:"0% 0%",transform:"scale3d("+zoom+","+zoom+",1)"});
    styles(rows,{width:"100%",height:"100%",margin:"0px",padding:"0px",horizontalAlign:"left"});
    const side=setting(item.key).placement.x<.5?"left":"right";
    rows.Children().forEach(row=>own(row,"horizontalAlign",side));
    const journal=p.FindChildTraverse("CS2InsightPersistentNotices");
    if(journal){styles(journal,{horizontalAlign:side,margin:"0px"});journal.Children().forEach(row=>own(row,"horizontalAlign",side));}
}
function arrange(){
    const W=root.actuallayoutwidth,H=root.actuallayoutheight;
    if(!W||!H)return;
    const size=W+"x"+H;if(lastSize!==size){
        resetStyles();
        if(lastSize){combatLayoutReady=false;lastSize=size;return;}
        lastSize=size;
    }
    wanted=new Map();
    const hasBottomGroup=Object.prototype.hasOwnProperty.call(layout.components,"bottom-decoration");
    // Both kill bursts are native siblings of the card. They can be recreated
    // between inventory scans and must never inherit the card's placement.
    const bottom=inventory.bottomPanel;
    if(!visibleItem(hasBottomGroup ? "bottom-decoration" : "hud-HA__kills") && valid(bottom)){
        for(const id of ["hud-HA__kills--fx","hud-HA__Specialkills--fx"]){
            const fx=bottom.FindChildTraverse(id);
            if(valid(fx))styles(fx,{visibility:"collapse",opacity:"0"});
        }
    }
    if(holdsCombatLayout() && !combatLayoutReady)return;
    const ancestorsOfShown=new Set();
    // A hide-all layout can explicitly opt one message type back in. The
    // shared Status host must remain visible while its POV rows are in use.
    if(povMessages && layout.defaultVisible===false && (visibleItem("radio") || visibleItem("chat"))
        && typeof advancedPovVisualsActive==="function" && advancedPovVisualsActive()){
        ancestorsOfShown.add("Status");
    }
    Object.keys(layout.components).forEach(k=>{
        if(!visibleItem(k)||!inventory.items.has(k))return;
        while(k.includes("/")){k=k.slice(0,k.lastIndexOf("/"));ancestorsOfShown.add(k);}
    });
    boxes=new Map();placedGroups.clear();
    // The game can re-show the spectator plate between layout passes. Hide
    // the whole strip (including its kill particles) only when no part is wanted.
    const bottomHidden=["health","ammo","spectator","bottom-decoration"].every(k=>!visibleItem(k));
    if(bottomHidden && valid(inventory.bottomPanel) && !inventory.bottomKeys.some(k=>
        ancestorsOfShown.has(k) || setting(k).visible===true)){
        styles(inventory.bottomPanel,{opacity:"0",visibility:"collapse"});
    }
    // Sample native geometry before altering any ancestor in this frame.
    // Percentage-sized native children otherwise stretch to the new paint area.
    const affected=new Set();
    inventory.items.forEach(item=>{
        if(!valid(item.panel))return;
        let host=false;
        for(let p=item.panel.GetParent();p&&p!==root;p=p.GetParent()){
            if(paintHosts.has(p)){host=true;break;}
        }
        if(host)affected.add(item.key);
        const r=readRect(item.panel);
        if(r && (!nativeBounds.has(item.panel) || (!host && !paintHosts.has(item.panel) && !motion.has(item.key)))){
            nativeBounds.set(item.panel,{rect:r});
        }
    });
    nativeBounds.forEach((_,p)=>{if(!valid(p))nativeBounds.delete(p);});
    inventory.items.forEach(item=>{
        const p=item.panel,key=item.key;
        if(!valid(p))return;
        const grouped=hasBottomGroup && bottomDecorations.has(key);
        const show=visibleItem(grouped ? "bottom-decoration" : key);
        if(!show && !ancestorsOfShown.has(key)){
            own(p,"opacity","0");own(p,"hittest",false);own(p,"hittestchildren",false);
            // CS2 animates the spectator plate's opacity when the observed
            // player changes. Collapse just its name and weapon container.
            if(key==="spectator"){
                own(p,"visibility","collapse");
                p.Children().forEach(child=>own(child,"visibility","collapse"));
            }
        }
        // Hiding must not grow a paint host or reposition its visible siblings.
        const place=show ? setting(grouped ? "bottom-decoration" : key).placement : null;
        // Position each native component in the game's un-stretched viewport.
        const anchor=p;
        const parent=boxes.get(item.parent), inherited=parent?parent.totalScale:1;
        let measured=componentRect(item);
        const host=anchor===p && paintHosts.get(p);
        if(host && measured){
            // Children can leave an already-placed group. Its editable bounds
            // are still the group's content, not the enlarged transparent surface.
            const scale=inherited*(motion.has(key)?motion.get(key).zoom:1);
            measured={x:measured.x+Math.max(0,host.x/host.scale)*scale,
                y:measured.y+Math.max(0,host.y/host.scale)*scale,w:host.rect.w,h:host.rect.h};
        }
        const native=nativeBounds.get(p), resized=affected.has(key) && native && measured && !paintHosts.has(p);
        // Both sides of the native health/ammo strip fill their parent's
        // height. Keep that height when its paint surface grows. Money, notices
        // and player names must keep measuring their live, changing contents.
        if(resized && (key==="health" || key==="ammo")){
            own(p,"height",native.rect.h/p.actualuiscale_y+"px");
            measured=Object.assign({},measured,{h:native.rect.h});
        }
        if(resized && bottomDecorations.has(key)){
            styles(p,{width:native.rect.w/p.actualuiscale_x+"px",height:native.rect.h/p.actualuiscale_y+"px"});
            measured=Object.assign({},measured,{w:native.rect.w,h:native.rect.h});
        }
        const base=baseSize(item,measured,W,H,inherited);
        const b=place?(grouped?geo.bottomDecoration(key,place,W,H,layout.coordinateSpace):geo.box(place,W,H,base[0],base[1],layout.coordinateSpace)):measured?
            {x:measured.x,y:measured.y,w:measured.w*inherited,h:measured.h*inherited}:
            {x:(W-base[0])/2,y:(H-base[1])/2,w:base[0],h:base[1]};
        if(!place && key==="killfeed"){
            const pos=readRect(p.FindChildTraverse("VisibleNotices"));
            b.w=base[0];b.h=base[1];b.x=W-b.w;b.y=Math.max(0,Math.min(H-b.h,pos?pos.y:60*H/1080));
        }
        if(place && key==="killfeed")moveFeed(item,b,W,H);
        else if(place && measured)moveNative(item,anchor,measured,b,inherited,true);
        else if(show && resized && !item.parent && (bottomDecorations.has(key) || ["health","ammo","emblem","spectator","HudMoney","weapons",
                "CS2InsightCombatStatsHud","CS2InsightInputHud"].includes(key))
                && (motion.has(key) || Math.abs(measured.x-native.rect.x)>1 || Math.abs(measured.y-native.rect.y)>1)){
            // Preserve only known stable HUD anchors displaced by a shared
            // paint surface. Generic alerts/hints own animated CSS transforms;
            // overwriting those would uncollapse their blank background bars.
            moveNative(item,p,measured,{x:native.rect.x,y:native.rect.y,w:measured.w,h:measured.h},1,false);
        }
        // Other unedited owners retain their native CSS transforms/animations.
        else if(!place)motion.delete(key);
        b.base=base;b.present=!!measured;b.visible=show;
        b.totalScale=place && measured?b.w/measured.w:inherited;
        if(place)placedGroups.set(p,b);
        boxes.set(key,b);
    });
    releaseUnused();
    paintHosts.forEach((_,p)=>{if(!wanted.has(p) || !wanted.get(p).has("padding"))paintHosts.delete(p);});
}
function render(){
    const here = typeof hudRootPanel === "function" ? hudRootPanel() : (function(){
        let p=$.GetContextPanel();while(p && p.GetParent())p=p.GetParent();return p;
    })();
    if(!valid(here)){$.Schedule(.15,render);return;}
    if(here!==root){
        root=here;inventory=null;nextScan=0;
        motion.clear();paintHosts.clear();nativeBounds.clear();changed.clear();
    }
    if(active){
        if(!inventory || Date.now()>=nextScan)refresh();
        arrange();
    }
    $.Schedule(.075,render);
}
$.Schedule(0,render);
