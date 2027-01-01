const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

// Exercise the actual button callback and controller shipped in the playback VPK.
const source = fs.readFileSync(path.join(__dirname, 'pov_advanced_playback_template.vpk'), 'utf8');
function section(from, until) {
    const start = source.indexOf(from);
    const end = source.indexOf(until, start);
    assert.ok(start >= 0 && end > start, from);
    return source.slice(start, end);
}
function playback(language = 'schinese') {
    const commands = [];
    const noop = () => {};
    const label = {style: {}, IsValid: () => true};
    const button = {style: {}, IsValid: () => true, GetChildCount: () => 1, GetChild: () => label};
    const ctx = vm.createContext({
        advancedPlayback: {}, advancedPovVisualsEnabled: true, advancedHudHidden: false,
        inputHudUnavailable: false, advancedOptionButtons: {}, advancedOptionLabels: {},
        inputHudRow: {}, advancedCreateButton(parent, text, fn) { button.click = fn; return button; },
        mirroredScoreboardActive: false, GameInterfaceAPI: {ConsoleCommand(cmd) {
            if (cmd.endsWith('showscores')) commands.push(cmd);
        }},
        $: {Language: () => language, Schedule: noop}, advancedSyncRadar: noop,
        findTeamCounterRoot: noop, findHudTraverse: noop, advancedSetPanelRuntimeVisible: noop,
        advancedSpectatorInfoPanels: () => [], restoreAdvancedTeamCounterPanels: noop,
        advancedApplyNativeSpectatorHud: noop, restoreNativeRadarForAdvancedSpectator: noop,
        radarHud: null, radarUnclipHud: null, hideRadioHud: noop, advancedRenderMenu: noop,
        advancedApplyQuickOptions() { ctx.advancedRefreshQuickOptionButtons(); },
        currentPovXuid: () => 'p', inputTracksByXuid: {p: []}, inputMaskAt: () => 1 << 12,
        runtimeInputHudVisible: () => false, hideInputHud: noop, clearInputAudio: noop,
    });
    const fns = ['advancedChinese','advancedCopy','advancedStyleButton','advancedSetButtonText',
        'advancedRefreshQuickOptionButtons','advancedToggleQuickOption','advancedApplyPlaybackProfile',
        'setMirroredScoreboardActive','releaseMirroredScoreboard','updateMirroredScoreboard','updateInputHud'];
    vm.runInContext(section('    const INPUT_HUD_SCOREBOARD_BIT =', ';') + ';\n'
        + section('    const advancedQuickOptions =', '    let advancedLastRadarMode')
        + fns.map(name => section('    function ' + name + '(', '\n    }') + '\n    }').join('\n')
        + '\n' + section('            const followTab =', '            advancedRefreshInputHudButtons();'), ctx);
    return {ctx, button, label, commands};
}

test('TAB follow starts off and can change on a paused tick with the input overlay hidden', () => {
    const {ctx, button, label, commands} = playback();
    const frame = () => ctx.updateInputHud({nTick: 64, bIsPaused: true});
    assert.equal(label.text, '跟随 TAB 关');
    frame();
    ctx.advancedApplyPlaybackProfile('pov');
    frame();
    assert.deepEqual(commands, []);
    button.click();
    assert.equal(label.text, '跟随 TAB 开');
    frame(); frame();
    assert.deepEqual(commands, ['+showscores']);
    button.click(); frame();
    assert.deepEqual(commands, ['+showscores','-showscores']);
    button.click(); button.click();
    assert.equal(commands.length, 2); // no release of a manually opened scoreboard
});

test('leaving POV, losing the player or scrubbing off TAB releases only a mirrored board', () => {
    const {ctx, button, label, commands} = playback('english');
    assert.equal(label.text, 'Follow TAB OFF');
    button.click();
    const held = () => ctx.updateMirroredScoreboard(1 << 12);
    for (const profile of ['demo','hidden']) {
        held();
        ctx.advancedApplyPlaybackProfile(profile);
        assert.equal(button.enabled, false);
        button.click(); held();
        ctx.advancedApplyPlaybackProfile('pov');
        assert.equal(button.enabled, true);
        assert.equal(label.text, 'Follow TAB ON');
    }
    held(); ctx.updateMirroredScoreboard(0);
    held(); ctx.updateInputHud(null);
    held(); ctx.inputTracksByXuid = {}; ctx.updateInputHud({nTick: 30});
    ctx.inputHudUnavailable = true; held();
    ctx.inputHudUnavailable = false; ctx.advancedPlayback = null; held();
    assert.deepEqual(commands, Array(5).fill(['+showscores','-showscores']).flat());
});
