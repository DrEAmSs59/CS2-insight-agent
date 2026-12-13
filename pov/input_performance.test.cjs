const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync(require('node:path').join(__dirname, 'voice_hud_injection.js'), 'utf8');

function context(names, values) {
    const ctx = vm.createContext(values);
    for (const name of names) {
        const start = source.indexOf('    function ' + name + '(');
        assert.ok(start >= 0, name);
        vm.runInContext(source.slice(start, source.indexOf('\n    }', start) + 6), ctx);
    }
    return ctx;
}

test('mouse smoothing matches both original passes as history grows, shrinks and rewinds', () => {
    const ctx = context(['smoothMousePath'], {});
    for (const n of [0, 1, 2, 4, 24, 24, 7, 3, 24]) {
        const raw = Array.from({length: n}, (_, i) => ({tick: 70 + i, x: i * 0.37, y: Math.sin(i)}));
        const snapshot = JSON.stringify(raw);
        let expected = raw;
        for (let pass = 0; pass < 2; pass++) {
            expected = expected.map((p, i, points) => i === 0 || i === n - 1 ? p : {
                tick: p.tick,
                x: (points[i - 1].x + 2 * p.x + points[i + 1].x) / 4,
                y: (points[i - 1].y + 2 * p.y + points[i + 1].y) / 4,
            });
        }
        assert.deepEqual(JSON.parse(JSON.stringify(ctx.smoothMousePath(raw))), expected);
        assert.equal(JSON.stringify(raw), snapshot);
    }
});

test('sliding the full mouse trail keeps interior lines and matches a fresh draw', () => {
    let writes = 0;
    const panel = () => ({IsValid: () => true, style: new Proxy({}, {
        set(o, k, v) { if (k === 'position') writes++; o[k] = v; return true; },
    })});
    const points = Array.from({length: 30}, (_, tick) => ({x: tick, y: tick % 7, tick}));
    let path = points.slice(0, 24);
    const make = () => context(['smoothMousePath', 'mouseCssPx', 'mouseCssDegrees', 'updateMouseMotionPad'], {
        advanceMousePath: () => path, inputMousePad: panel(), inputMouseHeadDot: panel(),
        inputMouseTrailSegments: Array.from({length: 23}, panel),
    });
    const ctx = make();
    function draw(target) {
        target.updateMouseMotionPad([1], 'a', path.at(-1).tick);
        return target.inputMouseTrailSegments.filter(s => s.visible).map(s => ({...s.style}));
    }
    draw(ctx);
    path = points.slice(1, 25);
    writes = 0;
    const frame = draw(ctx);
    assert.ok(writes <= 6, 'only the two smoothed ends plus the head need positioning');
    assert.deepEqual(frame, draw(make()));
    for (path of [points.slice(6), points.slice(15), points.slice(0, 9)]) {
        assert.deepEqual(draw(ctx), draw(make()));
    }
});

test('stationary mouse skips rendering until expiry, POV change or seek', () => {
    let draws = 0;
    const panel = () => ({IsValid: () => true, style: {}});
    const ctx = context(['mouseSampleIndexAtOrBefore', 'mouseVisualDelta', 'panMousePathAtEdge',
        'trimMousePath', 'appendMousePathSample', 'resetMousePath', 'advanceMousePath',
        'mouseCssPx', 'mouseCssDegrees', 'updateMouseMotionPad'], {
        inputMousePad: panel(), inputMouseHeadDot: panel(), inputMouseTrailSegments: [panel(), panel()],
        MOUSE_PATH_VISUAL_SCALE: 1, MOUSE_PATH_MAX_VISUAL_STEP: 10, MOUSE_PAD_EDGE_INSET: 2,
        MOUSE_TRAIL_WINDOW_TICKS: 48, MOUSE_TRAIL_POINT_COUNT: 24, MOUSE_PAD_WIDTH: 80, MOUSE_PAD_HEIGHT: 80,
        TRANSIENT_HUD_TICK_JUMP_THRESHOLD: 64, inputMousePathXuid: '', inputMousePathLastTick: -1,
        smoothMousePath(points) { draws++; return points; },
    });
    const samples = [[2, 3, 4], [7, 0, 0]];
    for (let tick = 2; tick <= 50; tick++) ctx.updateMouseMotionPad(samples, 'a', tick);
    assert.equal(draws, 1);
    assert.equal(ctx.inputMouseHeadDot.visible, true);
    ctx.updateMouseMotionPad(samples, 'a', 51);
    assert.equal(ctx.inputMouseHeadDot.visible, false);
    ctx.updateMouseMotionPad(samples, 'a', 2);
    assert.equal(ctx.inputMouseHeadDot.style.position, '40.000px 41.000px 0px');
    ctx.updateMouseMotionPad([[2, 1, 2]], 'b', 2);
    assert.equal(ctx.inputMouseHeadDot.style.position, '38.000px 39.000px 0px');
    assert.equal(draws, 4);
});

test('held key reuse leaves audio, TAB, mouse and weapon pulses on their original ticks', () => {
    let scans = 0, audio = 0, tabs = 0, mouse = 0;
    const hud = {};
    const ctx = context(['updateInputHud', 'weaponSlotPulseAt', 'inputMaskAt'], {
        currentPovXuid: () => 'p', advancedPlayback: false, inputTracksByXuid: {p: [[1, 1]]},
        runtimeInputHudVisible: () => true, ensureInputHud: () => hud, inputHudDisplayMode: 'always',
        inputHudRenderedTick: -1, inputHudRenderedXuid: '', inputAudioEnabled: true,
        inputAudioEdgesByXuid: {}, handSwitchTracksByXuid: {}, mouseTracksByXuid: {},
        weaponSelectTracksByXuid: {p: [[5, 2]]}, INPUT_HUD_WEAPON_SELECT_HOLD_TICKS: 12,
        inputKeyPanels: [{panel: {IsValid: () => true}, weaponSlot: 2}],
        styleKey(panel, pressed) { scans++; panel.pressed = pressed; },
        advanceInputAudio() { audio++; }, updateMirroredScoreboard() { tabs++; }, updateMouseMotionPad() { mouse++; },
    });
    for (let nTick = 1; nTick <= 24; nTick++) {
        ctx.updateInputHud({nTick});
        assert.equal(ctx.inputKeyPanels[0].panel.pressed, nTick >= 5 && nTick <= 17);
    }
    assert.deepEqual([scans, audio, tabs, mouse], [3, 24, 24, 24]);
});

test('combat values follow layout changes and redraw when seeking to an earlier state', () => {
    let layouts = 0, writes = 0;
    const hud = {IsValid: () => true};
    const states = [{tick: 1, kills: 1, roundDamage: 20}, {tick: 5, kills: 1, roundDamage: 40},
        {tick: 8, kills: 2, roundDamage: 100}];
    const ctx = context(['updateCombatStatsHud', 'combatStatAt'], {
        combatStatsHudEnabled: true, combatStats: {}, advancedPlayback: true, advancedHudHidden: false,
        currentPovXuid: () => 'p', combatStatesForXuid: () => states, combatStatsRenderedXuid: '',
        advancedPovVisualsActive: () => true, combatStatsHud: hud, ensureCombatStatsHud: () => hud,
        findHudTraverse() {}, positionCombatStatsHud() { layouts++; },
        setCombatDigitPanel(panel, value) { writes++; panel.value = value; },
        combatKdaKillsPanel: {}, combatKdaDeathsPanel: {}, combatKdaAssistsPanel: {},
        combatRoundDamagePanel: {}, combatTotalDamagePanel: {},
    });
    for (let nTick = 1; nTick <= 10; nTick++) ctx.updateCombatStatsHud({nTick});
    assert.deepEqual([layouts, writes, ctx.combatKdaKillsPanel.value, ctx.combatRoundDamagePanel.value],
        [10, 15, 2, 100]);
    ctx.updateCombatStatsHud({nTick: 6});
    assert.deepEqual([ctx.combatKdaKillsPanel.value, ctx.combatRoundDamagePanel.value], [1, 40]);
});
