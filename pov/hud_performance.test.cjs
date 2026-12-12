const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync(require('node:path').join(__dirname, 'voice_hud_injection.js'), 'utf8');
function fn(name) {
    const start = source.indexOf('    function ' + name + '(');
    assert.ok(start >= 0, name);
    return source.slice(start, source.indexOf('\n    }', start) + 6);
}
function context(names, values) {
    const ctx = vm.createContext(values);
    vm.runInContext(names.map(fn).join('\n'), ctx);
    return ctx;
}

test('input HUD creates retained keys and trail segments without Canvas and reuses its panels', () => {
    const created = [];
    const root = {FindChildTraverse: () => null};
    const ctx = context(['styleKey', 'createInputKey', 'createMouseMotionPad', 'applyInputHudPlacement', 'ensureInputHud'], {
        inputHud: null, findHudRoot: () => root, INPUT_HUD_WIDTH: 390,
        inputHudScalePercent: 100, inputHudDisplayMode: 'hybrid',
        runtimeInputHudPosition: () => 'bottom_center', inputHudViewportHeight: () => 1080,
        inputHudAppliedSignature: '', INPUT_HUD_CENTER_DROP_PX: 50, INPUT_HUD_SIDE_DROP_PX: 150,
        INPUT_HUD_CONTENT_LEFT_PX: 4, INPUT_HUD_CONTENT_RIGHT_PX: 331,
        MOUSE_PAD_WIDTH: 78, MOUSE_PAD_HEIGHT: 70, MOUSE_TRAIL_POINT_COUNT: 24,
        $: {CreatePanel(type, parent, id) {
            const panel = {type, parent, id, style: {}, IsValid: () => true};
            created.push(panel); return panel;
        }}});
    const hud = ctx.ensureInputHud();
    assert.equal(created.filter(p => p.type === 'UICanvas').length, 0);
    assert.equal(ctx.inputKeyPanels.length, 19);
    assert.equal(ctx.inputMouseTrailSegments.length, 23);
    assert.equal(ctx.inputKeyPanels.find(k => k.panel.text === 'W').panel.style.backgroundColor, '#2A2D34');
    const count = created.length;
    assert.equal(ctx.ensureInputHud(), hud);
    assert.equal(created.length, count);
});

test('mouse trail reuses geometry and hides stale segments after rewind or POV reset', () => {
    let points = [{x: 10, y: 12}, {x: 14, y: 16}, {x: 18, y: 16}], writes = 0;
    const segments = Array.from({length: 3}, () => ({IsValid: () => true,
        style: new Proxy({}, {set(o, k, v) { writes++; o[k] = v; return true; }})}));
    const head = {IsValid: () => true, style: {}};
    const ctx = context(['mouseCssPx', 'mouseCssDegrees', 'updateMouseMotionPad'], {
        inputMousePad: {IsValid: () => true}, inputMouseHeadDot: head,
        inputMouseTrailSegments: segments, advanceMousePath: () => points,
        smoothMousePath: p => p});
    ctx.updateMouseMotionPad([1], 'pov', 100);
    assert.equal(segments[0].visible, true);
    assert.equal(segments[2].visible, false);
    assert.equal(head.style.position, '15.000px 13.000px 0px');
    const initialWrites = writes;
    ctx.updateMouseMotionPad([1], 'pov', 101);
    assert.equal(writes, initialWrites);
    points = [{x: 20, y: 21}];
    ctx.updateMouseMotionPad([1], 'other-pov', 90);
    assert.ok(segments.every(p => !p.visible));
    assert.equal(head.style.position, '17.000px 18.000px 0px');
    points = [];
    ctx.updateMouseMotionPad([], 'other-pov', 89);
    assert.equal(head.visible, false);
    assert.equal(ctx.inputMousePad.visible, false);
});

test('key style updates on transitions and rebuilt panels, but not on held states', () => {
    const ctx = context(['styleKey'], {});
    for (const mouse of [false, true]) {
        let writes = 0;
        const panel = {_insightMouseButton: mouse, style: new Proxy({}, {set(o, k, v) { writes++; o[k] = v; return true; }})};
        ctx.styleKey(panel, false, mouse);
        const idleWrites = writes, idle = JSON.stringify(panel.style);
        ctx.styleKey(panel, false, mouse);
        assert.equal(writes, idleWrites);
        ctx.styleKey(panel, true, mouse);
        assert.ok(writes > idleWrites);
        assert.equal(panel.style.color, '#FFFFFF');
        assert.equal(panel.style.backgroundColor, '#E07F0A');
        assert.match(panel.style.boxShadow, /#E07F0A8C/);
        const heldWrites = writes;
        ctx.styleKey(panel, true, mouse);
        assert.equal(writes, heldWrites);
        ctx.styleKey(panel, false, mouse);
        assert.equal(JSON.stringify(panel.style), idle);
        const rebuilt = {_insightMouseButton: mouse, style: {}};
        ctx.styleKey(rebuilt, false, mouse);
        assert.equal(JSON.stringify(rebuilt.style), idle);
    }
});

test('overlapping HUD search roots are visited once, with distinct same-id panels preserved', () => {
    const calls = new Map();
    function panel(parent) {
        const p = {id: 'same-id', IsValid: () => true, GetParent: () => parent,
            FindChildTraverse() { calls.set(p, (calls.get(p) || 0) + 1); return null; }};
        return p;
    }
    const root = panel(null), controller = panel(root), radar = panel(root), other = panel(null);
    const ctx = context(['findHudTraverse'], {controller, hudRootPanel: () => root,
        $: {GetContextPanel: () => other}, findNativeRadar: () => radar});
    ctx.findHudTraverse('absent');
    assert.equal(calls.size, 4);
    assert.ok([...calls.values()].every(count => count === 1));
});

test('each radar update suppresses stock icons once and shares a fresh scale and panel snapshot across effects', () => {
    let hides = 0, projections = 0;
    const native = {}, hud = {IsValid: () => true}, snapshots = [];
    const ctx = context(['prepareNativeRadarHost', 'updateRadarHud'], {
        advancedPlayback: false, advancedHudHidden: false, advancedPovVisualsEnabled: true,
        radarRetryPending: false, enemyIntelLastTick: -1,
        radarTrack: {players: []}, radarHud: hud, radarUnclipHud: null,
        controller: {GetDemoControllerState: () => ({nTick: 100})},
        currentPovXuid: () => 'pov', resolvePovTeam: () => 3,
        findNativeRadar: () => native, hideNativeRadarPlayerIcons: () => hides++,
        resolveMapTransformHost: () => hud,
        ensurePovRadarFx: () => ({revision: ++projections}),
        nativeRadarCenteredScale: () => 1, nativeRadarIconScale: () => 1,
        updatePlantedBombMarker() {},
        updatePovUnclipFx: (...args) => snapshots.push(args.at(-1)),
        updatePovSoundRings: (...args) => snapshots.push(args.at(-1)),
        updateRadarCombatBorder() {}, $: {Schedule() {}}});
    ctx.ensureRadarHud = () => ctx.prepareNativeRadarHost();
    ctx.updateRadarHud({nTick: 100});
    ctx.updateRadarHud({nTick: 100}); // Even the same paused tick may have new native geometry.
    assert.equal(hides, 2);
    assert.equal(projections, 2);
    assert.equal(snapshots.length, 4);
    assert.ok(snapshots.slice(0, 2).every(x => x === snapshots[0]));
    assert.ok(snapshots.slice(2).every(x => x === snapshots[2]));
    assert.notEqual(snapshots[0], snapshots[2]);
});

test('native visual pass shares one snapshot, refreshes after seek, and isolates callback failures', () => {
    let state = {nTick: 100, xuid: 'a'}, reads = 0, schedules = 0;
    const seen = [], errors = [];
    const values = {controller: {GetDemoControllerState() { reads++; return state; }},
        nativeHudErrors: {}, povHudFeaturesEnabled: true,
        radarTrack: {}, killFeedbackEvents: [], combatStats: {}, combatStatsHudEnabled: true,
        INPUT_HUD_REFRESH_SECONDS: 0.016,
        $: {Schedule() { schedules++; }, Msg: x => errors.push(x)}};
    for (const name of ['updateInputHud', 'updateCombatStatsHud', 'watchDemoTimeJumps', 'updateRadarHud', 'updateKillFeedback']) {
        values[name] = x => seen.push(x);
    }
    const ctx = context(['renderHudPart', 'updateNativeHudFrame'], values);
    ctx.updateNativeHudFrame();
    assert.equal(reads, 1);
    assert.ok(seen.every(x => x === state));
    state = {nTick: 10, xuid: 'b'}; // Backward seek and a different POV, same wall-clock instant.
    ctx.updateNativeHudFrame();
    assert.equal(reads, 2);
    assert.ok(seen.slice(5).every(x => x === state));
    ctx.updateInputHud = function inputFailure() { throw new Error('rebuilt'); };
    ctx.updateNativeHudFrame();
    assert.equal(schedules, 3);
    assert.equal(seen.length, 14);
    assert.equal(errors.length, 1);
    ctx.povHudFeaturesEnabled = false;
    ctx.updateInputHud = x => seen.push(x);
    const before = seen.length;
    ctx.updateNativeHudFrame();
    // Auxiliary spectator recording retains input/timeline updates only.
    assert.equal(seen.length - before, 2);
});

test('native HUD resolves root and player once per pass, never across seeks or controller calls', () => {
    let uid = '1', reads = 0, walks = 0;
    const root = {IsValid: () => true, GetParent: () => null};
    const state = {nTick: 100};
    const seen = [];
    const values = {
        controller: {GetDemoControllerState: () => state, GetParent() { walks++; return root; }},
        GameStateAPI: {GetHudPlayerXuid() { reads++; return uid; }},
        nativeHudErrors: {}, povHudFeaturesEnabled: true,
        radarTrack: {}, killFeedbackEvents: [], combatStats: {}, combatStatsHudEnabled: true,
        INPUT_HUD_REFRESH_SECONDS: 0.016, $: {Schedule() {}, Msg: assert.fail},
        visualState: null, visualRoot: null, visualXuid: undefined,
    };
    function sample(snapshot) {
        assert.equal(ctx.hudRootPanel(), root);
        seen.push(ctx.currentPovXuid(snapshot));
    }
    for (const name of ['updateInputHud', 'updateCombatStatsHud', 'watchDemoTimeJumps', 'updateRadarHud', 'updateKillFeedback']) {
        values[name] = sample;
    }
    const ctx = context(['normalizeXuid', 'currentPovXuid', 'hudRootPanel', 'renderHudPart', 'updateNativeHudFrame'], values);
    ctx.updateNativeHudFrame();
    uid = '2';
    state.nTick = 90;
    ctx.updateNativeHudFrame();
    uid = '3';
    sample(state);
    assert.deepEqual(seen, [...Array(5).fill('1'), ...Array(5).fill('2'), '3']);
    assert.equal(reads, 3);
    assert.equal(walks, 3);
});

test('event lookup preserves ties and excludes the previous tick after a rewind', () => {
    const ctx = context(['firstEventAfter'], {});
    const events = [1, 4, 4, 4, 6, 9].map(tick => ({tick}));
    assert.equal(ctx.firstEventAfter(events, 4), 4);
    assert.equal(ctx.firstEventAfter(events, 12), 6);
    assert.equal(ctx.firstEventAfter(events, 3), 1);
    assert.equal(ctx.firstEventAfter([], 3), 0);
});

test('retained child lookup retries misses and replaces invalidated panels', () => {
    let child = null, searches = 0;
    const root = {IsValid: () => true, FindChildTraverse() { searches++; return child; }};
    const ctx = context(['findRetainedChild'], {});
    assert.equal(ctx.findRetainedChild(root, 'Radar'), null);
    child = {IsValid: () => true};
    assert.equal(ctx.findRetainedChild(root, 'Radar'), child);
    assert.equal(ctx.findRetainedChild(root, 'Radar'), child);
    assert.equal(searches, 2);
    child.IsValid = () => false;
    child = {IsValid: () => true};
    assert.equal(ctx.findRetainedChild(root, 'Radar'), child);
    assert.equal(searches, 3);
});

test('owned radar styles skip unchanged values, including zero and empty values', () => {
    let writes = 0;
    const panel = {style: new Proxy({}, {set(o, k, v) { writes++; o[k] = v; return true; }})};
    const ctx = context(['setHudStyle'], {});
    ctx.setHudStyle(panel, 'opacity', '0');
    ctx.setHudStyle(panel, 'opacity', '0');
    ctx.setHudStyle(panel, 'position', '');
    ctx.setHudStyle(panel, 'position', '');
    assert.equal(writes, 2);
    ctx.setHudStyle(panel, 'opacity', '1');
    assert.equal(writes, 3);
});

test('sound rings keep their slots and avoid layout writes while a step is held', () => {
    const anchor = {IsValid: () => true};
    let writes = 0;
    const ring = () => ({
        IsValid: () => true, GetParent: () => anchor,
        style: new Proxy({}, {set(obj, key, value) { writes++; obj[key] = value; return true; }}),
        BHasClass: () => false, RemoveClass() {}, _insightSoundKey: '', visible: false,
    });
    const fx = {soundRings: [ring(), ring()], soundSlotKeys: ['', '']};
    const ctx = context(['povSoundKey', 'setHudStyle', 'assignPovSoundsToSlots',
        'paintPovSoundRingOnAnchor', 'hideInsightSoundRings'], {povRadarFx: fx});
    const a = {step: true, stepStateId: 'a', durationMs: 1000, tick: 100};
    const b = {...a, stepStateId: 'b'};
    ctx.assignPovSoundsToSlots(fx, [a, b]);
    assert.equal(ctx.assignPovSoundsToSlots(fx, [b, a])[0], a);
    const first = fx.soundRings[0];
    const paint = (tick, size) => ctx.paintPovSoundRingOnAnchor(first, anchor, size, a, false, tick, 64);
    paint(100, 24);
    assert.equal(first.style.brightness, '1.2');
    paint(101, 24);
    assert.equal(first.style.brightness, '1');
    const stable = writes;
    paint(102, 24);
    assert.equal(writes, stable);
    paint(103, 28);
    assert.equal(first.style.width, '28px');
    ctx.hideInsightSoundRings();
    assert.ok(fx.soundSlotKeys.every(key => key === ''));
    assert.equal(first.visible, false);
    paint(104, 28);
    assert.equal(first.visible, true);
    assert.equal(first.style.brightness, '1.2');
});
