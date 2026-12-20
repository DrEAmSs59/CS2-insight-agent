"""OBS-only Panorama controller composed into existing Free session templates."""

OBS_CONTROLLER_JS = r'''
    const encodedRecordingControl = packed[21] || null;
    const recordingControllerOnly = Boolean(encodedRecordingControl && encodedRecordingControl[3]);
    const recordingControl = encodedRecordingControl && encodedRecordingControl[0] === 1 ? {
        sessionId: encodedRecordingControl[1],
        segments: encodedRecordingControl[2].map(function (row) {
            return {operationId: row[0], startTick: row[1], endTick: row[2],
                targetSlot: row[3], targetXuid: row[4], mode: row[5], seekTick: row[1]};
        }),
    } : null;
    /* OBS_SESSION_CONTROLLER */
'''


def compose_recording_controller(source):
    anchor = "    $.Schedule(0, ensureDemoVoicesUnmuted);"
    if source.count(anchor) != 1:
        raise ValueError("OBS recording template startup boundary changed")
    # updateNativeHudFrame runs outside the startup branch and needs this
    # binding in the enclosing scope, including after a controller-only cut.
    flag = "    const povHudFeaturesEnabled = Boolean(recordingPovVisualsEnabled || advancedPlayback);"
    if source.count(flag) != 1:
        raise ValueError("OBS HUD startup boundary changed")
    source = source.replace(flag, "")
    startup = flag + """
    if (recordingControl) $.Schedule(0, recordingControlTick);
    if (recordingControllerOnly) {
        if (sessionConsoleCommands.length) $.Schedule(0, applySessionConsoleCommandsAfterDemoLoad);
    } else {
"""
    begin = source.index("    function applySessionConsoleCommandsAfterDemoLoad() {")
    end = source.index("    function advancedLocalizedUtilityName", begin)
    source = source[:begin] + SESSION_COMMAND_JS + OBS_CONTROLLER_JS + source[end:]
    source = source.replace("const SESSION_CONSOLE_COMMAND_PASSES = 3", "const SESSION_CONSOLE_COMMAND_PASSES = 1")
    # Keep recording-only appendices (scoreboard, killfeed) reachable with HUD off.
    end = source.rindex("\n})();")
    return (source[:end] + "\n    }" + source[end:]).replace(anchor, startup + anchor)


SESSION_COMMAND_JS = r'''
    function applySessionConsoleCommandsAfterDemoLoad() {
        if (!sessionConsoleCommands.length
                || sessionConsoleCommandPasses >= SESSION_CONSOLE_COMMAND_PASSES) {
            return;
        }
        const state = controller.GetDemoControllerState();
        if (!state) {
            $.Schedule(0.1, applySessionConsoleCommandsAfterDemoLoad);
            return;
        }
        for (const cmd of sessionConsoleCommands) GameInterfaceAPI.ConsoleCommand(cmd);
        sessionConsoleCommandPasses += 1;
    }

'''
