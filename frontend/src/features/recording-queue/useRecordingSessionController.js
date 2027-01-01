import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { hasMapEffects } from "../../utils/recordingMapQueue.js";
import { recordingMapSettings } from "../../utils/recordingSessionSettings.js";
import API from "../../api/api";
import { useRecordingQueue } from "../../stores/recordingQueueStore";
import { messageFromApiCode } from "../../utils/apiErrorMessages";
import { obsConnectionMessage, recordingFailureText } from "../../utils/recordingErrorMessages.js";
import { formatRecordingApiError, parseRecordingApiError } from "../../utils/formatRecordingApiError";
import {
  recordingAbortToastKind,
  recordingQueueHadUnexpectedCs2Exit,
  recordingQueueWasAborted,
  unexpectedCs2ExitRecoveryMessageKey,
} from "../../utils/recordingAbort";
import {
  applySessionObsTransitionToRequests,
  buildRecordingQueueRequestsFromQueue,
} from "../../utils/recordingBatch";
import { splitRecordWarmupConfirmPayload } from "../../utils/warmupDefaults";
import { recordingVpkRecoverySummary } from "../../utils/recordingRecovery.js";
import { normalizePovVoiceMode } from "../../utils/povVoiceMode.js";
import { normalizeInputHudPosition } from "../../utils/inputHudPlacement.js";
import { applyRecordingPlayerAliases, recordingAliasDemoTargets } from "../../utils/playerAliases.js";

/** Owns one recording session from preflight through recovery and result reporting. */
export function useRecordingSessionController({
  t,
  setProgressText,
  setQueueDrawerOpen,
  queue,
  clearQueue,
  obsConfig,
  uploadedDemos,
  parsedMatches,
  demoLibraryItems,
}) {
  const [batchRecording, setBatchRecording] = useState(false);
  const [recordingAbortRequested, setRecordingAbortRequested] = useState(false);
  const recordingAbortRequestedRef = useRef(false);
  const [recordingResults, setRecordingResults] = useState(null);
  const [recordingResultModalOpen, setRecordingResultModalOpen] = useState(false);
  const [recordingBlockedMessage, setRecordingBlockedMessage] = useState("");
  const [recordingBlockedCode, setRecordingBlockedCode] = useState(null);
  const [recordingRecoveryPrompt, setRecordingRecoveryPrompt] = useState({
    configRecoveryNeeded: null,
    povRecoveryNeeded: false,
  });
  const [recordWarmupOpen, setRecordWarmupOpen] = useState(false);
  const [recordingAliasDemos, setRecordingAliasDemos] = useState([]);
  const recordingSceneRequests = useMemo(() => {
    if (!recordWarmupOpen) return [];
    return buildRecordingQueueRequestsFromQueue(queue, useRecordingQueue.getState().globalPacing,
      uploadedDemos, parsedMatches, demoLibraryItems);
  }, [recordWarmupOpen, queue, uploadedDemos, parsedMatches, demoLibraryItems]);
  const [warmupIntent, setWarmupIntent] = useState(null);
  const [configBackupStatus, setConfigBackupStatus] = useState(null);
  const [configBackupLoading, setConfigBackupLoading] = useState(false);

  const refreshConfigBackupStatus = useCallback(async () => {
    setConfigBackupLoading(true);
    try {
      const { data } = await API.get("/config-backup/status");
      const nextStatus = data && typeof data === "object" ? data : null;
      setConfigBackupStatus(nextStatus);
      return nextStatus;
    } catch (error) {
      const failedStatus = {
        fetch_failed: true,
        message: formatRecordingApiError(error, t, t("app.backendConnectFail")),
      };
      setConfigBackupStatus(failedStatus);
      return failedStatus;
    } finally {
      setConfigBackupLoading(false);
    }
  }, [t]);

  useEffect(() => {
    void refreshConfigBackupStatus();
  }, [refreshConfigBackupStatus]);

  const openBatchWarmup = useCallback(async () => {
    if (!queue.length) return;
    setProgressText(t("app.checkingPlayerConfig"), { loading: true });
    try {
      const { data: status } = await API.get("/config-backup/status");
      setConfigBackupStatus(status && typeof status === "object" ? status : null);
      if (status?.restore_required) {
        setProgressText("");
        setRecordingBlockedMessage(t("app.recordBlockedConfigNotRestored"));
        setRecordingBlockedCode("RECORDING_CONFIG_RESTORE_REQUIRED");
        return;
      }
    } catch {
      if (configBackupStatus?.restore_required) {
        setProgressText("");
        setRecordingBlockedMessage(t("app.recordBlockedConfigNotRestored"));
        setRecordingBlockedCode("RECORDING_CONFIG_RESTORE_REQUIRED");
        return;
      }
    }

    setProgressText(t("app.checkingObsConnection"), { loading: true });
    try {
      const { data } = await API.post("/obs/config-check", obsConfig);
      if (!data?.connected) {
        setProgressText(obsConnectionMessage(data, t), { isError: true });
        return;
      }
    } catch (error) {
      setProgressText(obsConnectionMessage(error.response?.data?.detail, t), { isError: true });
      return;
    }
    try {
      setRecordingAliasDemos(recordingAliasDemoTargets(buildRecordingQueueRequestsFromQueue(
        queue, useRecordingQueue.getState().globalPacing, uploadedDemos, parsedMatches, demoLibraryItems,
      )));
    } catch (error) {
      setProgressText(formatRecordingApiError(error, t, t("app.recordStartFailed")), { isError: true });
      return;
    }
    setQueueDrawerOpen(false);
    setWarmupIntent("batch");
    setRecordWarmupOpen(true);
    setProgressText("");
  }, [configBackupStatus, obsConfig, queue, uploadedDemos, parsedMatches, demoLibraryItems, setProgressText, setQueueDrawerOpen, t]);

  const handleWarmupConfirm = useCallback(async (warmupPayload, scenePlan) => {
    const reviewedScenes = new Map(scenePlan?.items.map(item => [item.request_id, item]));
    const intent = warmupIntent;
    const { warmupForApi, session } = splitRecordWarmupConfirmPayload(warmupPayload);
    setRecordWarmupOpen(false);
    if (intent !== "batch") {
      setWarmupIntent(null);
      return;
    }

    setWarmupIntent(null);
    if (!queue.length) return;
    recordingAbortRequestedRef.current = false;
    setRecordingAbortRequested(false);
    setRecordingRecoveryPrompt({ configRecoveryNeeded: null, povRecoveryNeeded: false });
    setRecordingResults(null);
    setRecordingResultModalOpen(false);
    setBatchRecording(true);
    setProgressText(t("common.preparingMapResources"), { loading: true });

    let openResultsAfterRecording = false;
    try {
      let requests = scenePlan?.requests ?? buildRecordingQueueRequestsFromQueue(
        queue,
        useRecordingQueue.getState().globalPacing,
        uploadedDemos,
        parsedMatches,
        demoLibraryItems,
      );
      if (!requests.length) {
        setProgressText(t("app.queueNoRecordableClips"));
        return;
      }
      requests = applySessionObsTransitionToRequests(requests, session);
      requests = applyRecordingPlayerAliases(requests, session.player_aliases_by_demo);
      const povHud = {
        enabled: session.experimental_pov_enabled,
        radar_mode: 0,
        teamcounter_numeric: Boolean(warmupForApi?.pov_teamcounter_numeric),
        voice_mode: normalizePovVoiceMode(warmupForApi?.pov_voice_mode),
        input_hud_enabled: session.input_hud_enabled !== false,
        input_hud_position: normalizeInputHudPosition(session.input_hud_position),
        input_hud_display_mode: "hybrid",
        input_audio_enabled: session.input_audio_enabled === true,
        combat_stats_hud_enabled: session.combat_stats_hud_enabled !== false,
      };
      const body = {
        requests,
        warmup: warmupForApi,
        obs: obsConfig,
        cs2_extra_launch_args: session.cs2_extra_launch_args,
        record_inject_console_lines: session.record_inject_console_lines,
        skybox: { id: session.recording_skybox },
        ...recordingMapSettings(session),
        pov_hud: povHud,
      };
      if (!recordingAbortRequestedRef.current) {
        setProgressText(t("common.preparingMapResources"), { loading: true });
      }
      const { data } = await API.post("recording/queue", body);
      const results = Array.isArray(data) ? data : [];

      const requestQueueItems = {};
      requests.forEach((request) => {
        const queueItemId = request.source_ref?.queue_item_id;
        if (!queueItemId) return;
        const queueItem = queue.find((item) => item.id === queueItemId);
        if (queueItem) requestQueueItems[request.request_id] = queueItem;
      });
      const annotatedResults = results.map((result, index) => ({
        ...result,
        _queueItem: requestQueueItems[result?.request_id] ?? null,
        _index: index,
        _scene: reviewedScenes.get(result?.request_id),
      }));
      if (results.length > 0 && results.every((result) => result?.success)) clearQueue();
      setRecordingResults(annotatedResults);
      openResultsAfterRecording = true;

      const unexpectedCs2Exit = recordingQueueHadUnexpectedCs2Exit(results);
      const aborted = recordingQueueWasAborted(results, recordingAbortRequestedRef.current);
      if (unexpectedCs2Exit) {
        const unexpectedExitResult = results.find(
          (item) => item?.error_code === "RECORDING_CS2_EXITED"
            || String(item?.error || "").toLowerCase() === "cs2_exited_unexpectedly",
        );
        const reportedRecovery = unexpectedExitResult?.recovery;
        const vpkRecovery = recordingVpkRecoverySummary(results);
        const vpkEnabled = vpkRecovery.enabled || session.experimental_pov_enabled
          || session.recording_skybox !== "default"
          || session.recording_map_material !== "default"
          || session.recording_weather_effect !== "default"
          || Object.values(session.recording_map_overrides || {}).some(hasMapEffects)
          || povHud.voice_mode !== "mute" || povHud.input_hud_enabled;
        const backupStatus = await refreshConfigBackupStatus();
        let povStatus = null;
        if (vpkEnabled) {
          try {
            const { data: nextPovStatus } = await API.get("experimental/pov/status");
            povStatus = nextPovStatus && typeof nextPovStatus === "object"
              ? nextPovStatus
              : { fetch_failed: true };
          } catch {
            povStatus = { fetch_failed: true };
          }
        }
        const configRecoveryNeeded = reportedRecovery?.player_config_restore_verified
          ? reportedRecovery.player_config_restored !== true
          : Boolean(backupStatus?.restore_required || backupStatus?.fetch_failed);
        const povRecoveryNeeded = !vpkEnabled
          ? false
          : vpkRecovery.enabled && vpkRecovery.state !== "unverified"
            ? vpkRecovery.state !== "restored"
            : Boolean(povStatus?.needs_restore || povStatus?.fetch_failed);
        setRecordingRecoveryPrompt({ configRecoveryNeeded, povRecoveryNeeded });
        setRecordingBlockedMessage(t(unexpectedCs2ExitRecoveryMessageKey({
          configRecoveryNeeded,
          povEnabled: vpkEnabled,
          povRecoveryNeeded,
          povRecoveryMode: vpkRecovery.detail?.verification_mode,
        })));
        setRecordingBlockedCode("RECORDING_CS2_EXITED");
        setProgressText(t("app.unexpectedCs2ExitToast"), { isError: true });
      } else if (aborted) {
        const backupStatus = await refreshConfigBackupStatus();
        const toastKind = recordingAbortToastKind(backupStatus, results);
        if (toastKind === "restore_pending") {
          setProgressText(t("app.abortRestorePending"), { isError: true });
        } else if (toastKind === "unverified") {
          setProgressText(t("app.abortRestoreUnverified"), { isError: true });
        } else if (toastKind === "not_needed") {
          setProgressText(t("app.abortConfigNotModified"), { autoDismissMs: 5000 });
        } else {
          setProgressText(t("app.abortCompleted"), { autoDismissMs: 5000 });
        }
      } else {
        const failed = results.find(item => item?.success === false);
        if (failed) {
          setProgressText(recordingFailureText(failed, t, true), { isError: true, autoDismissMs: 5000 });
        } else {
          setProgressText("", { autoDismissMs: 100 });
        }
      }
    } catch (error) {
      const { text: detail, code: blockedCode } = parseRecordingApiError(
        error,
        t,
        t("common.requestFail"),
      );
      if (error.response?.status === 409 || error.response?.status === 422) {
        setRecordingBlockedMessage(detail || t("app.recordStartFailed"));
        setRecordingBlockedCode(blockedCode);
      }
      const toastKey = recordingAbortRequestedRef.current ? "app.abortFail" : "app.batchRecordFail";
      setProgressText(t(toastKey, { msg: detail }), { isError: true });
    } finally {
      recordingAbortRequestedRef.current = false;
      setRecordingAbortRequested(false);
      setBatchRecording(false);
      if (openResultsAfterRecording) {
        setRecordingResultModalOpen(true);
      }
      void refreshConfigBackupStatus();
    }
  }, [
    clearQueue,
    demoLibraryItems,
    obsConfig,
    parsedMatches,
    queue,
    refreshConfigBackupStatus,
    setProgressText,
    t,
    uploadedDemos,
    warmupIntent,
  ]);

  const handleRestorePlayerConfig = useCallback(async () => {
    setProgressText(t("app.restoringPlayerConfig"), { loading: true });
    try {
      const { data } = await API.post("/config-backup/restore");
      const message = data?.ok
        ? messageFromApiCode(data?.code, t) || t("app.playerConfigRestored")
        : messageFromApiCode(data?.code, t) || t("app.playerConfigRestorePartial");
      setProgressText(message, { autoDismissMs: data?.ok ? 3000 : 4000 });
      await refreshConfigBackupStatus();
    } catch (error) {
      const detail = error.response?.data?.detail;
      if (error.response?.status === 409 && detail?.code === "CS2_RUNNING") {
        setRecordingBlockedMessage(t("app.restoreBlockedCs2Running"));
        setRecordingBlockedCode("CS2_RUNNING");
      } else {
        setProgressText(t("app.restoreFail", {
          msg: formatRecordingApiError(error, t, t("common.requestFail")),
        }), { autoDismissMs: 5000, isError: true });
      }
      await refreshConfigBackupStatus();
    }
  }, [refreshConfigBackupStatus, setProgressText, t]);

  const handleOpenConfigBackupDir = useCallback(async () => {
    try {
      const { data } = await API.post("/config-backup/open-dir");
      if (data && data.ok === false && data.backup_dir) {
        setProgressText(
          `${messageFromApiCode(data?.code, t) || t("app.openDirManual")} ${data.backup_dir}`,
        );
      }
    } catch (error) {
      setProgressText(t("app.openBackupDirFail", {
        msg: formatRecordingApiError(error, t, t("common.requestFail")),
      }), { isError: true });
    }
  }, [setProgressText, t]);

  const handleAbortBatchRecording = useCallback(async () => {
    if (recordingAbortRequestedRef.current) return;
    try {
      const { data } = await API.post("recording/abort");
      if (data?.status === "idle") {
        setProgressText(t("app.abortNoActive"), { autoDismissMs: 3000 });
        return;
      }
      recordingAbortRequestedRef.current = true;
      setRecordingAbortRequested(true);
      setProgressText(t("app.abortingRecording"), { loading: true });
    } catch (error) {
      setProgressText(t("app.abortFail", {
        msg: formatRecordingApiError(error, t, t("common.requestFail")),
      }), { isError: true });
    }
  }, [setProgressText, t]);

  const dismissWarmup = useCallback(() => {
    setRecordWarmupOpen(false);
    setWarmupIntent(null);
  }, []);

  const closeRecordingResults = useCallback(() => {
    setRecordingResultModalOpen(false);
  }, []);

  const clearRecordingResultsAndQueue = useCallback(() => {
    clearQueue();
    setRecordingResultModalOpen(false);
  }, [clearQueue]);

  const clearRecordingBlock = useCallback(() => {
    setRecordingBlockedMessage("");
    setRecordingBlockedCode(null);
    setRecordingRecoveryPrompt({ configRecoveryNeeded: null, povRecoveryNeeded: false });
  }, []);

  return {
    batchRecording,
    recordingAbortRequested,
    recordingResults,
    recordingResultModalOpen,
    recordingBlockedMessage,
    recordingBlockedCode,
    recordingRecoveryPrompt,
    recordWarmupOpen,
    recordingAliasDemos,
    recordingSceneRequests,
    configBackupStatus,
    configBackupLoading,
    refreshConfigBackupStatus,
    openBatchWarmup,
    handleWarmupConfirm,
    handleRestorePlayerConfig,
    handleOpenConfigBackupDir,
    handleAbortBatchRecording,
    dismissWarmup,
    closeRecordingResults,
    clearRecordingResultsAndQueue,
    clearRecordingBlock,
  };
}
