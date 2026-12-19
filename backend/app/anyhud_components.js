// Enumerate presentation owners from the mounted HUD. Menus, transport, popup
// hosts and the engine crosshair keep their native input and layout.
const protectedIds = new Set([
    "HudDemoController","DemoPlayback","HudReticle","HudBlur","ItemPreviewDebugManager",
    "PopupManager","ContextMenuManager","TooltipManager","BuyMenu","BuyMenuTeamCounterContainer",
    "MapOverview","QuickInventory","QuickGrenadesRadial","QuickUtilityItemRadial","RadialRadio",
    "RetakeLoadout","TeamIntroMenu","TeamSelectMenu","EndOfMatch","MapDraft","HudRosettaSelector"
]);
function protectedPanel(p) {
    const id=p.id || "";
    return protectedIds.has(id) || /^(AnyHud|CS2InsightAdvanced|QuickBuy)/.test(id)
        || p.paneltype === "CSGOHudDemoController";
}
const layoutContainers = new Set(["Hud","HudInWorld","HudTopCenter","HudTopLeft","HudTopRight",
    "HudLowerLeft","HudBottomCenter","HudBottomRight"]);
const componentNames = {
    radar:"雷达", killfeed:"击杀条", HudMoney:"金钱", health:"血量与护甲", ammo:"弹药",
    emblem:"中央头像与队徽", TeamLargeCT:"CT 玩家头像",TeamLargeT:"T 玩家头像",
    ScoreAndTimeAndBomb:"比分、时间与炸弹",TeamAll:"人数总览", spectator:"观战选手信息",
    "weapon-selection-list":"武器列表", "id-weapon-selection-list__always-on-container":"当前武器",
    "weapon-selection--armsrace-list":"军备竞赛武器", "hud-HA__kills":"击杀勋章",
    HudChat:"聊天",HudRadio:"无线电消息",Status:"语音状态",HudVote:"投票",
    HudWinPanel:"回合胜利",HudDeathPanel:"阵亡信息",HudDamageIndicator:"受击方向",
    HudHealthBars:"场景血条",HudInstructor:"操作提示",Scoreboard:"记分板",
    HudBottomGradient:"底部渐变",HudSpectatorVignetting:"观战暗角",HudPerfStatsBasics:"性能数据",
    HudGameIcons:"游戏状态图标",HudCompass:"罗盘",HudAutoDisconnect:"断线提示",
    HudAlerts:"游戏通知",HudProgressBar:"动作进度条",CSGOHudHintText:"提示文字",
    JoinPanelParent:"加入对局提示",JsHudLegendPanel:"按键说明",CS2InsightLocalSubtitles:"本地字幕",
    HudDMBonusPanel:"死斗奖励",HudMissionPanel:"任务",HudRetake:"回防提示",
    HudMutatorsPanel:"模式规则",HudVanityLoadout:"装备展示",HudHighlightClip:"精彩片段",
    CS2InsightInputHud:"键鼠输入",CS2InsightCombatStatsHud:"交火统计",CS2InsightRadioHud:"语音字幕",
    CS2InsightPovDeath:"死亡效果",CS2InsightDeathTint:"死亡染色",CS2InsightDeathBlackout:"死亡黑场",
    CS2InsightPovDamage:"受伤效果",CS2InsightFlashWash:"闪光效果",
    "hud-HA__kills--fx":"击杀粒子","hud-HA__Specialkills--fx":"特殊击杀粒子",
    "hud-HA-armor":"护甲", "hud-HA-health":"血量",HealthBar:"血量条",
    ScoreAndTime:"比分与计时",BombStatus:"炸弹状态",PlayerCount:"存活人数"
};
const frequentKeys = ["radar","killfeed","health","ammo","HudMoney","TeamLargeCT","TeamLargeT",
    "ScoreAndTimeAndBomb","weapon-selection-list","emblem","spectator","HudChat","CS2InsightInputHud"];
function childEntries(panel) {
    const counts = Object.create(null);
    return panel.Children().map(child => {
        const id=String(child.id || child.paneltype || "Panel").replace(/[^a-zA-Z0-9_.:-]/g,"_");
        const n=(counts[id] || 0)+1; counts[id]=n;
        const avatar=/^Avatar(\d+)$/.exec(id);
        const title=componentNames[id] || (avatar?"头像栏位 "+(Number(avatar[1])%10+1):child.id || child.paneltype);
        return {panel:child, id:n===1?id:id+":"+n, title:title+(n===1?"":" "+n)};
    }).filter(c => !protectedPanel(c.panel));
}
function hudInventory(root, layout, scope) {
    const items=new Map(), primary=[], children=new Map();
    let bottomPanel=null, bottomKeys=[];
    const requested=new Set();
    function request(key, include) {
        if(include && key)requested.add(key);
        while(key.indexOf("/")>=0){key=key.slice(0,key.lastIndexOf("/"));requested.add(key);}
    }
    request(scope,true);
    Object.keys(layout.components).forEach(k=>request(k,false));
    function add(panel,key,title,parent) {
        if(protectedPanel(panel))return;
        const item={key:key,panel:panel,title:title || componentNames[key] || key,parent:parent || ""};
        items.set(key,item);
        if(!parent)primary.push(key);
        if(requested.has(key)){
            const list=[];children.set(key,list);
            childEntries(panel).forEach(c=>{
                const k=key+"/"+c.id;list.push(k);add(c.panel,k,c.title,key);
            });
        }
    }
    // Split native composites at semantic anchors; retain every other sibling
    // as an editable component without moving it out of its native parent.
    function split(owner,anchors) {
        const targets=new Map(), ancestors=new Set();
        anchors.forEach(a=>{
            let hit=owner.FindChildTraverse(a[0]); if(!hit)return;
            if(a[2])hit=hit.GetParent();
            targets.set(hit,a[1]);
            for(let p=hit.GetParent();p && p!==owner;p=p.GetParent())ancestors.add(p);
        });
        if(!targets.size){add(owner,owner.id || owner.paneltype);return;}
        function visit(p,path) {
            childEntries(p).forEach(c=>{
                const k=path+"."+c.id;
                if(targets.has(c.panel))add(c.panel,targets.get(c.panel));
                else if(ancestors.has(c.panel))visit(c.panel,k);
                else add(c.panel,k,componentNames[c.panel.id] || c.title);
            });
        }
        visit(owner,owner.id || owner.paneltype);
    }
    const controlAncestors=new Set();
    [typeof controller === "undefined" ? null : controller, root.FindChildTraverse("HudDemoController"),
        root.FindChildTraverse("CS2InsightAdvancedMenu")].forEach(control=>{
        for(let p=control && control.GetParent();p && p!==root;p=p.GetParent())controlAncestors.add(p);
    });
    function scan(p,path) {
        childEntries(p).forEach(c=>{
            const q=c.panel, id=q.id || "", type=q.paneltype;
            if(controlAncestors.has(q) || layoutContainers.has(id) || (!id && type==="Panel")){
                scan(q,path+"."+c.id); return;
            }
            if(type==="CSGOHudHealthAmmoCenter"){
                bottomPanel=q;
                const start=primary.length;
                split(q,[["hud-HA-main","health",true],["hud-WPN-main","ammo"],["HudSpecplayer__Avatar","emblem",true],
                    ["jsHudSpecplayer__Bg","spectator"],["hud-HA__kills","hud-HA__kills"]]);
                bottomKeys=primary.slice(start);
                return;
            }
            if(type==="CSGOHudTeamCounter"){add(q.FindChildTraverse("TeamCounter") || q,"topbar","头像与回合信息");return;}
            if(type==="CSGOHudWeaponSelection"){add(q.FindChildTraverse("weapon-selection-list") || q,"weapons","装备栏");return;}
            const k=id==="HudRadar"?"radar":id==="HudDeathNotice"?"killfeed":c.id;
            add(q,items.has(k)?path+"."+k:k, componentNames[k] || c.title);
        });
    }
    const hud=root.FindChildTraverse("Hud");
    if(hud)scan(hud,"Hud");
    childEntries(root).forEach(c=>{
        if(/^CS2Insight/.test(c.panel.id))add(c.panel,c.id,componentNames[c.id]||c.title);
    });
    // Voice speakers and text history share the stock Status owner with radio
    // alerts. Edit the actual lanes without moving/hiding unrelated messages.
    const voice=root.FindChildTraverse("VoicePanel");
    if(voice)add(voice,"voice","语音提示");
    const chat=root.FindChildTraverse("ChatHistoryText");
    if(chat)add(chat,"chat","文字聊天");
    primary.sort((a,b)=>{
        const order=k=>{const i=frequentKeys.indexOf(k);return i<0?100:i;};
        return order(a)-order(b) || (a<b?-1:a>b?1:0);
    });
    return {items,primary,children,bottomPanel,bottomKeys};
}
