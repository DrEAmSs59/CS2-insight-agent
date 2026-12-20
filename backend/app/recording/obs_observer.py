"""Application-owned OBS observer tracking composed into the session VPK.

All cuts seek before selection. BOT cuts additionally follow the offline
body timeline. Other playback and recording templates are left untouched.
"""
import json


def normalize_obs_commands(lines):
    """Preserve ordered setup and never open an interactive console."""
    result = []
    for line in lines:
        # Never turn text inside a quoted bind or alias into a separate command.
        quoted = False
        escaped = False
        start = 0
        for index, char in enumerate(str(line) + ";"):
            if char == '"' and not escaped:
                quoted = not quoted
            escaped = char == "\\" and not escaped
            if char != ";" or quoted:
                continue
            command = str(line)[start:index].strip()
            start = index + 1
            if not command:
                continue
            if command.startswith("//"):
                break
            name = command.split()[0].strip('"').lower()
            if name not in {"showconsole", "toggleconsole", "hideconsole"}:
                result.append(command)
        if quoted:
            raise ValueError("OBS 录制指令的引号未闭合")
    return result


def validate_timeline(rows, start, end, slot, pawn):
    if not isinstance(rows, list) or not rows:
        raise ValueError("OBS 身体时间线缺失")
    result = []
    previous = start - 1
    for row in rows:
        if (not isinstance(row, dict)
                or any(type(row.get(k)) is not int for k in ("tick", "slot", "pawn"))
                or not previous < row["tick"] <= end or row["tick"] < start
                or not 1 <= row["slot"] <= 64 or not 0 <= row["pawn"] < 0x4000):
            raise ValueError("OBS 身体时间线无效")
        result.append({k: row[k] for k in ("tick", "slot", "pawn")})
        previous = row["tick"]
    if result[0] != {"tick": start, "slot": slot, "pawn": pawn} or pawn <= 0:
        raise ValueError("OBS 身体时间线起点与录制目标不一致")
    return result


def expected_body(rows, tick):
    return next((row for row in reversed(rows) if row["tick"] <= tick), None)


# This is code owned by the app, bundled with Python like other recording
# orchestration. No extension file, DLL export or game-memory address is used.
OBS_OBSERVER_JS = r'''
    let obsObserverSeekOperation = "";
    let obsObserverSelectionPending = false;
    let obsObserverRetry = null;

    function obsObserverBody(operation, tick) {
        const rows = obsObserverTargets[operation.operationId];
        if (!rows) return null;
        let result = null;
        for (const row of rows) {
            if (row.tick > tick) break;
            result = row;
        }
        return result;
    }

    function obsObserverPawn(state) {
        const pawn = state && state.nSpectatingPlayerId;
        return Number.isInteger(pawn) && pawn > 0 && pawn < 16384 ? pawn : 0;
    }

    function obsObserverReady(state, operation) {
        const rows = obsObserverTargets[operation.operationId];
        if (!rows) return state.nObserverMode === 2 && sameXuid(currentPovXuid(state), operation.targetXuid);
        const tick = Number(state.nTick);
        const body = obsObserverBody(operation, tick)
            || (Math.abs(tick - operation.startTick) <= 4 ? rows[0] : null);
        return Boolean(body && body.pawn > 0 && state.nObserverMode === 2
            && obsObserverPawn(state) === body.pawn);
    }

    function obsObserverReselect(state, operation) {
        if (!obsObserverSelectionPending) return false;
        const body = obsObserverBody(operation, Number(state.nTick))
            || {slot:operation.targetSlot};
        if (state.bIsPaused) recordingControlResume();
        GameInterfaceAPI.ConsoleCommand("spec_mode " + operation.mode);
        GameInterfaceAPI.ConsoleCommand("spec_player " + body.slot);
        obsObserverSelectionPending = false;
        recordingControlLastCommandMs = recordingControlNowMs();
        return true;
    }

    function obsObserverPrepare(state, operation) {
        // The preceding cut can end after this player died. Select only after
        // seeking into this cut, where the offline reader verified a live body.
        if (obsObserverSeekOperation !== operation.operationId) {
            obsObserverSeekOperation = operation.operationId;
            obsObserverRetry = null;
            obsResetScoreboard();
            recordingControlPause();
            recordingControlGotoTick(operation.startTick);
            return true;
        }
        if (obsObserverSelectionPending) {
            if (Math.abs(Number(state.nTick) - operation.startTick) > 4) {
                if (recordingControlNowMs() - recordingControlPhaseStartedMs > 12000) {
                    recordingControlFail("obs_target_seek_timeout", state);
                }
                return true;
            }
            return obsObserverReselect(state, operation);
        }
        return false;
    }

    function obsObserverFollow(state, operation) {
        if (!obsObserverTargets[operation.operationId]) return false;
        const tick = Number(state.nTick);
        const body = obsObserverBody(operation, tick);
        if (!body) {
            recordingControlFail("obs_body_timeline_missing", state);
            return true;
        }
        // A verified dead interval keeps CS2's death camera; reacquire on
        // the next live spawn or takeover, including a different controller.
        if (!body.pawn || (state.nObserverMode === 2 && obsObserverPawn(state) === body.pawn)) {
            obsObserverRetry = null;
            return false;
        }
        const now = recordingControlNowMs();
        const key = operation.operationId + ":" + body.tick;
        if (!obsObserverRetry || obsObserverRetry.key !== key || tick < obsObserverRetry.last) {
            obsObserverRetry = {key: key, first: tick, started: now, last: -1};
        }
        const retry = obsObserverRetry;
        if (tick - retry.first > 16 || now - retry.started > 2000) {
            recordingControlFail("obs_takeover_observer_mismatch", state);
            return true;
        }
        if (retry.last < 0 || tick - retry.last >= 4) {
            GameInterfaceAPI.ConsoleCommand("spec_mode " + operation.mode);
            GameInterfaceAPI.ConsoleCommand("spec_player " + body.slot);
            retry.last = tick;
        }
        return false;
    }
'''


OBS_CONTROL_JS = r'''
    let recordingControlIndex = 0;
    let recordingControlPhase = "boot";
    let recordingControlPhaseStartedMs = 0;
    let recordingControlLastCommandMs = 0;
    let recordingControlStableFrames = 0;
    let recordingControlStableTick = -1;
    let obsLastPoll = 0;
    let obsReadyTick = -1;

    function recordingControlNowMs() { return Date.now(); }
    function recordingControlOperation() { return recordingControl.segments[recordingControlIndex]; }
    function recordingControlPause() { controller.SetPaused(true); }
    function recordingControlResume() { controller.SetPaused(false); }
    function recordingControlGotoTick(tick) {
        controller.GotoTick(Math.max(0, Number(tick) | 0));
        obsObserverSelectionPending = true;
    }
    function recordingControlSetPhase(phase) {
        recordingControlPhase = phase;
        recordingControlPhaseStartedMs = recordingControlNowMs();
        recordingControlLastCommandMs = 0;
        recordingControlStableFrames = 0;
        recordingControlStableTick = -1;
        obsLastPoll = 0;
    }
    function recordingControlEmit(eventName, operation, state) {
        const tick = state ? Number(state.nTick) | 0 : -1;
        const xuid = state ? currentPovXuid(state) : "";
        $.Msg("CS2I_RC:" + recordingControl.sessionId + ":" + eventName
            + ":" + (operation ? operation.operationId : "none") + ":" + tick + ":" + xuid
            + ":body:" + obsObserverPawn(state)
            + ":" + (state && Number.isInteger(state.nObserverMode) ? state.nObserverMode : -1));
    }

    // Recording owns the scoreboard only for the lifetime of this Demo.
    // Half-time can raise it without our input track ever pressing TAB.
    function obsResetScoreboard() {
        GameInterfaceAPI.ConsoleCommand("-showscores");
        mirroredScoreboardActive = false;
    }
    function recordingControlFail(code, state) {
        recordingControlPhase = "failed";
        try { recordingControlPause(); obsResetScoreboard(); } catch (e) {}
        $.Msg("[CS2 Insight Recording] controller failure: " + code);
        recordingControlEmit("ERROR", recordingControlOperation(), state);
    }

    // Only the current operation's file can release this pause. Its sole
    // command is demo_resume, published after the matching OBS transition.
    function obsPoll(operation, gate, now) {
        if (now - obsLastPoll < 60) return;
        obsLastPoll = now;
        GameInterfaceAPI.ConsoleCommand("exec _insight_obs_" + recordingControl.sessionId
            + "_" + operation.operationId + "_" + gate);
    }

    function recordingControlTickInner() {
        if (!recordingControl || recordingControlPhase === "failed" || recordingControlPhase === "complete") return;
        const state = controller.GetDemoControllerState();
        if (!state || !isFinite(Number(state.nTick))) return;
        const now = recordingControlNowMs();
        const operation = recordingControlOperation();
        const tick = Number(state.nTick) | 0;
        if (recordingControlPhase === "boot") {
            if (sessionConsoleCommands.length && !sessionConsoleCommandPasses) {
                applySessionConsoleCommandsAfterDemoLoad();
                return;
            }
            controller.style.opacity = "0";
            controller.hittest = false;
            controller.hittestchildren = false;
            const demoHud = controller.GetParent();
            demoHud.SetHasClass("DemoControllerMinimal", false);
            demoHud.SetHasClass("DemoControllerFull", false);
            recordingControlEmit("BOOT", null, state);
            recordingControlSetPhase("target");
            return;
        }
        if (!operation) {
            recordingControlEmit("COMPLETE", null, state);
            recordingControlPhase = "complete";
            return;
        }
        if (recordingControlPhase === "target") {
            if (now - recordingControlPhaseStartedMs > 12000) return recordingControlFail("target_timeout", state);
            if (obsObserverPrepare(state, operation)) return;
            if (obsObserverReady(state, operation)) {
                recordingControlPause();
                recordingControlSetPhase("pause_before_seek");
            } else if (state.bIsPaused) {
                recordingControlResume();
            } else if (now - recordingControlLastCommandMs >= 180) {
                GameInterfaceAPI.ConsoleCommand("spec_mode " + operation.mode);
                GameInterfaceAPI.ConsoleCommand("spec_player " + operation.targetSlot);
                recordingControlLastCommandMs = now;
            }
            return;
        }
        if (recordingControlPhase === "pause_before_seek") {
            if (!state.bIsPaused) {
                if (now - recordingControlPhaseStartedMs > 3000) return recordingControlFail("pause_timeout", state);
                recordingControlPause();
                return;
            }
            recordingControlGotoTick(operation.startTick);
            recordingControlSetPhase("seek");
            return;
        }
        if (recordingControlPhase === "seek") {
            if (now - recordingControlPhaseStartedMs > 12000) return recordingControlFail("seek_timeout", state);
            if (Math.abs(tick - operation.startTick) > 4) {
                recordingControlStableFrames = 0;
                if (!state.bIsPaused) recordingControlPause();
                if (now - recordingControlPhaseStartedMs > 1000 && now - recordingControlLastCommandMs > 1000) {
                    recordingControlGotoTick(operation.startTick);
                    recordingControlLastCommandMs = now;
                }
                return;
            }
            if (obsObserverReselect(state, operation)) return;
            if (!state.bIsPaused) { recordingControlPause(); return; }
            if (!obsObserverReady(state, operation)) {
                recordingControlSetPhase("target");
                return;
            }
            if (tick !== recordingControlStableTick) {
                recordingControlStableTick = tick;
                recordingControlStableFrames = 0;
            }
            if (++recordingControlStableFrames >= 3) {
                obsResetScoreboard();
                for (const command of obsAfterSelection) GameInterfaceAPI.ConsoleCommand(command);
                obsReadyTick = tick;
                recordingControlSetPhase("ready");
                recordingControlEmit("READY", operation, state);
            }
            return;
        }
        if (recordingControlPhase === "ready") {
            if (!obsObserverReady(state, operation)) return recordingControlFail("obs_ready_body_changed", state);
            if (state.bIsPaused) {
                if (tick !== obsReadyTick) return recordingControlFail("obs_ready_tick_changed", state);
                obsPoll(operation, "start", now);
                return;
            }
            recordingControlEmit("STARTED", operation, state);
            recordingControlSetPhase("running");
            return;
        }
        if (recordingControlPhase === "running") {
            // Compare on the Demo clock. Server ticks have a different origin.
            if (tick >= operation.endTick || (state.bIsPaused && tick >= operation.endTick - 4)) {
                recordingControlPause();
                recordingControlSetPhase("end_pause");
            } else if (state.bIsPaused) {
                recordingControlFail("unexpected_pause", state);
            } else {
                obsObserverFollow(state, operation);
            }
            return;
        }
        if (recordingControlPhase === "end_pause") {
            if (!state.bIsPaused) { recordingControlPause(); return; }
            recordingControlEmit("ENDED", operation, state);
            if (recordingControlIndex + 1 === recordingControl.segments.length) {
                recordingControlEmit("COMPLETE", null, state);
                recordingControlPhase = "complete";
            } else {
                recordingControlSetPhase("await_advance");
            }
            return;
        }
        if (recordingControlPhase === "await_advance") {
            if (state.bIsPaused) { obsPoll(operation, "next", now); return; }
            recordingControlPause();
            obsResetScoreboard();
            recordingControlEmit("ADVANCED", operation, state);
            recordingControlIndex += 1;
            recordingControlSetPhase("target");
        }
    }
    function recordingControlTick() {
        try { recordingControlTickInner(); }
        catch (e) { recordingControlFail(String(e), controller.GetDemoControllerState()); }
        if (recordingControlPhase !== "failed" && recordingControlPhase !== "complete")
            $.Schedule(0.01, recordingControlTick);
    }
'''


def compose_obs_observer(source, control):
    segments = (control or {}).get("segments", [])
    if not segments:
        return source
    targets = {s["operation_id"]: validate_timeline(s["obs_body_timeline"],
               s["start_tick"], s["end_tick"], s["target_slot"], s["obs_body_timeline"][0]["pawn"])
               for s in segments if s.get("obs_body_timeline")}
    if control.get("capture_backend"):
        raise ValueError("OBS observer cannot be composed into native capture")

    start = "    /* OBS_SESSION_CONTROLLER */"
    end = "    function advancedLocalizedUtilityName"
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError("OBS controller boundary changed")
    before, tail = source.split(start)
    _, after = tail.split(end)
    # Reapply only commands selected by the director's post-spec allowlist.
    post = control.get("post_selection", [])
    if not isinstance(post, list) or any(c not in control.get("warmup", ()) for c in post):
        raise ValueError("OBS post-selection commands must be part of the warmup")
    payload = ("    const obsObserverTargets = " + json.dumps(targets, separators=(",", ":"))
               + ";\n    const obsAfterSelection = " + json.dumps(post) + ";\n")
    controller = OBS_CONTROL_JS.replace("    function recordingControlNowMs", payload + OBS_OBSERVER_JS
                                        + "\n    function recordingControlNowMs")
    source = before + controller + end + after
    mirror = "    function updateMirroredScoreboard(mask) {"
    if source.count(mirror) != 1:
        raise ValueError("OBS scoreboard boundary changed")
    return source.replace(mirror, mirror + """
        if (recordingControlPhase !== "running") return;""")
