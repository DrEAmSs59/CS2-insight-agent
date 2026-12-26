const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync(path.join(__dirname, 'voice_hud_injection.js'), 'utf8');

// Run the product functions, replacing only Panorama and the encoded fixture.
function functionSource(name, script = source) {
    const start = script.indexOf('    function ' + name + '(');
    assert.ok(start >= 0, name);
    const end = script.indexOf('\n    }', start) + 6;
    assert.ok(end > start, name);
    return script.slice(start, end);
}
test("carried C4 inherits the carrier heading on current and older template layouts", () => {
    function panel(_, parent, id) {
        return {
            id, parent, style: {}, AddClass() {}, SetImage() {}, SetScaling() {},
            IsValid() { return true; }, GetParent() { return this.parent; },
            SetParent(value) { this.parent = value; },
        };
    }
    const ctx = vm.createContext({$: {CreatePanel: panel}});
    vm.runInContext(functionSource("ensureRadarMarker"), ctx);
    const player = {}, root = panel("Panel", null, "root");
    ctx.ensureRadarMarker(player, root, 0);
    assert.equal(player.c4Icon.GetParent(), player.rotated);
    assert.equal(player.c4Icon.style.horizontalAlign, "center");
    assert.equal(player.c4Icon.style.verticalAlign, "center");
    // An already-created marker from a verified older template has the upright parent.
    player.c4Icon.SetParent(player.marker);
    vm.runInContext(fs.readFileSync(path.join(__dirname, "radar_carrier.js"), "utf8"), ctx);
    assert.equal(ctx.ensureRadarMarker(player, root, 0), player.marker);
    assert.equal(player.c4Icon.GetParent(), player.rotated);
    assert.equal(player.c4Icon.style.marginLeft, "0px");
});

const advanced = fs.readFileSync(path.join(__dirname, 'pov_advanced_playback_template.vpk'), 'utf8');
const radarPanel = () => ({visible: true, style: {}, IsValid: () => true});
function playback(hidden, initialMode = 0) {
    const raw = [1, 64000, [['76561198000000001', 'test', 2, 0]], [''], '', 6400, []];
    if (hidden !== undefined) raw.push(Number(hidden));
    const noop = () => {};
    const label = radarPanel();
    const button = {...radarPanel(), GetChildCount: () => 1, GetChild: () => label};
    const ctx = vm.createContext({
        raw, label, button, mode: initialMode, commands: [], native: radarPanel(),
        radarHud: radarPanel(), radarUnclipHud: radarPanel(), radarTrack: {}, radarRetryPending: false,
        advancedHudHidden: false, advancedPovVisualsEnabled: true, advancedMenuRootClaimed: false,
        advancedMenuPinned: false, advancedMenuVisible: false, advancedEnsureMenu: () => true,
        advancedOptionButtons: {radar: button}, advancedOptionLabels: {radar: 'Radar'},
        $: {Schedule: noop, Language: () => 'english'}, controller: {GetDemoControllerState: () => ({})},
        hudRootPanel: radarPanel, findNativeRadar: () => ctx.native, nativeDemoXrayEnabled: () => true,
        findTeamCounterRoot: noop, findHudTraverse: noop, advancedSpectatorInfoPanels: () => [],
        advancedApplyNativeSpectatorHud: noop, restoreAdvancedTeamCounterPanels: noop,
        restoreNativeRadarForAdvancedSpectator: noop, hideRadioHud: noop, advancedRenderMenu: noop,
        GameInterfaceAPI: {
            GetSettingString: () => String(ctx.mode),
            ConsoleCommand(command) {
                ctx.commands.push(command);
                if (command.startsWith('cl_drawhud_force_radar ')) ctx.mode = Number(command.split(' ')[1]);
            },
        },
    });
    const functions = [
        'normalizeXuid', 'decodeAdvancedPlayback', 'advancedChinese', 'advancedCopy',
        'advancedStyleButton', 'advancedSetButtonText', 'advancedRefreshQuickOptionButtons',
        'advancedReadRadarMode', 'advancedWriteRadarMode', 'advancedSyncRadar', 'advancedSetPanelRuntimeVisible',
        'advancedApplyRadarVisibility', 'advancedApplyQuickOptions', 'advancedToggleQuickOption',
        'advancedApplyPlaybackProfile', 'advancedMenuTick', 'updateRadarHud',
    ];
    const start = advanced.indexOf('    const advancedQuickOptions =');
    const end = advanced.indexOf('\n    //', start);
    assert.ok(start > 0 && end > start);
    vm.runInContext(functions.map(name => functionSource(name, advanced)).join('\n') +
        '\nvar advancedPlayback = decodeAdvancedPlayback(raw);\n' + advanced.slice(start, end), ctx);
    return ctx;
}

test('hidden launch survives a map reset, profile changes and a rebuilt radar without track data', () => {
    const ctx = playback(true);
    ctx.advancedMenuTick();
    ctx.advancedApplyQuickOptions();
    assert.equal(ctx.label.text, 'Radar OFF');
    for (const profile of ['demo', 'hidden', 'pov']) {
        ctx.advancedApplyPlaybackProfile(profile);
        ctx.updateRadarHud({nTick: 123});
        for (const panel of [ctx.native, ctx.radarHud, ctx.radarUnclipHud]) assert.equal(panel.visible, false);
    }
    ctx.radarTrack = null;
    ctx.native = radarPanel();
    ctx.advancedMenuTick();
    assert.equal(ctx.native.style.visibility, 'collapse');
    assert.deepEqual(ctx.commands.filter(command => command.startsWith('cl_drawhud_force_radar ')),
        ['cl_drawhud_force_radar -1']);
    ctx.mode = 0;
    ctx.advancedMenuTick();
    assert.equal(ctx.native.visible, true);
});

test('a getter stuck at zero cannot undo a hidden launch or trigger repeated writes', () => {
    const ctx = playback(true);
    ctx.GameInterfaceAPI.GetSettingString = () => '0';
    for (let tick = 0; tick < 10; tick++) ctx.advancedMenuTick();
    assert.equal(ctx.native.visible, false);
    assert.deepEqual(ctx.commands, ['cl_drawhud_force_radar -1']);
    ctx.advancedToggleQuickOption('radar');
    assert.equal(ctx.native.visible, true);
});

test('console and binds work with a closed menu, old payloads and temporary Hide HUD', () => {
    const ctx = playback(undefined);
    ctx.advancedMenuTick();
    ctx.advancedApplyQuickOptions();
    assert.equal(ctx.label.text, 'Radar ON');
    ctx.mode = -1;
    ctx.advancedMenuTick();
    assert.equal(ctx.label.text, 'Radar OFF');
    assert.equal(ctx.native.visible, false);
    ctx.advancedApplyPlaybackProfile('hidden');
    ctx.advancedToggleQuickOption('radar');
    ctx.mode = 0;
    ctx.advancedMenuTick();
    assert.equal(ctx.button.enabled, false);
    assert.equal(ctx.native.visible, false);
    ctx.advancedApplyPlaybackProfile('demo');
    assert.equal(ctx.button.enabled, true);
    assert.equal(ctx.native.visible, true);
    assert.equal(ctx.native.style.visibility, null);
    assert.equal(ctx.native.style.opacity, null);
    assert.ok(!ctx.commands.some(command => command.startsWith('cl_drawhud_force_radar ')));
});

test('radar button changes only radar and respects an immediate console override', () => {
    const ctx = playback(false);
    ctx.advancedToggleQuickOption('radar');
    assert.equal(ctx.native.visible, false);
    ctx.mode = 0;
    ctx.advancedMenuTick();
    assert.equal(ctx.native.visible, true);
    ctx.advancedToggleQuickOption('radar');
    ctx.advancedToggleQuickOption('radar');
    assert.deepEqual(ctx.commands, ['cl_drawhud_force_radar -1', 'cl_drawhud_force_radar -1', 'cl_drawhud_force_radar 0']);
});

test('first console hide, float fallback, unavailable getters and non-advanced sessions', () => {
    const ctx = playback(false, -1);
    ctx.GameInterfaceAPI.GetSettingString = () => { throw Error('unavailable'); };
    ctx.GameInterfaceAPI.GetSettingFloat = () => ctx.mode;
    ctx.advancedMenuTick();
    assert.equal(ctx.native.visible, false);
    ctx.mode = 1;
    ctx.advancedMenuTick();
    assert.equal(ctx.native.visible, true);
    delete ctx.GameInterfaceAPI.GetSettingFloat;
    ctx.advancedToggleQuickOption('radar');
    ctx.advancedMenuTick();
    assert.equal(ctx.native.visible, false);
    ctx.advancedPlayback = null;
    ctx.native = radarPanel();
    ctx.advancedMenuTick();
    assert.equal(ctx.native.visible, true);
});
