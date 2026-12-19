// Never infer a bad password from a connection timeout or an empty response.
const OBS_ERROR_RULES = [
  [/cs2 launch failed|cs2\.exe not found/, "ObsLaunch"],
  [/previous obs stop is not confirmed/, "ObsPrevious"],
  [/obs is already recording/, "ObsBusy"],
  [/obs game capture did not produce a video frame/, "ObsPicture"],
  [/incorrect password|invalid password|wrong password|password rejected|密码不正确|密码错误/, "ObsPassword"],
  [/without a confirmed output path/, "ObsPath"],
  [/pauserecord.*stoprecord/, "ObsPauseStop"],
  [/pauserecord unconfirmed.*recording stopped|obs pause fell back to stop/, "ObsStoppedEarly"],
  [/pauserecord/, "ObsPause"],
  [/resumerecord/, "ObsResume"],
  [/startrecord/, "ObsStart"],
  [/stoprecord|insight-owned obs recording could not be stopped/, "ObsStop"],
  [/selection command not delivered/, "SpecCommand"],
  [/no fresh player feedback/, "SpecFeedback"],
  [/different player observed|wrong player spectated|panorama ready xuid .*does not match/, "SpecDifferent"],
  [/未确认目标身体|bot 接管|bot takeover/, "Bot"],
  [/panorama ready tick .*does not match/, "SeekMismatch"],
  [/timed out waiting for panorama started/, "ReplayPending"],
  [/timed out waiting for panorama ended/, "EndTimeout"],
  [/unexpected_pause/, "UnexpectedPause"],
  [/restoration was not verified|恢复未通过|游戏设置没有完整恢复/, "Restore"],
  [/demo_pause command not delivered/, "DemoPause"],
  [/demo_resume|kp_6|silent start acknowledgement/, "DemoControl"],
  [/spec verify|无法确认录制视角|无法确认玩家|缺少可供 gsi 核验|未找到可核验的存活身体/, "Perspective"],
  [/gototick|seek_timeout|seek failed/, "DemoSeek"],
  [/voice isolation|voice mask injection/, "VoiceFilter"],
  [/obs connection|obs websocket|connect to obs|connecting to obs/, "ObsConnection"],
];

function failedSegment(result) {
  const segments = Array.isArray(result?.segment_results) ? result.segment_results : result?.segments;
  if (!Array.isArray(segments)) return null;
  // An optional victim view may have been skipped before the terminal failure.
  const failures = segments.filter(s => s?.status && !["ok", "completed"].includes(s.status));
  const exact = failures.find(s => s.error && s.error === result.error);
  if (exact) return exact;
  // Do not attach an unrelated skipped clip to a later file-level failure.
  if (/startrecord|stoprecord|pauserecord|resumerecord|output path|library/i.test(result?.error || "")) return null;
  return failures.at(-1);
}

export function obsConnectionMessage(data, t) {
  if (data?.error_code === "OBS_LAUNCH_FAILED") return t("queue.errorObsAppLaunch");
  if (data?.path_ok === false) return t("queue.errorObsPathSetup");
  if (data?.error_code === "OBS_PASSWORD_REJECTED") return t("queue.errorObsPassword");
  return t("queue.errorObsConnection");
}

export function recordingErrorMessage(result, t) {
  const code = result?.error_code;
  const error = String(result?.error || "").trim().toLowerCase();
  if (code === "RECORDING_ABORTED" || /^(recording_aborted|aborted|cancelled)$/.test(error)) {
    return t("queue.errorCancelled");
  }
  if (code === "RECORDING_NOT_STARTED") return t("queue.errorNotStarted");
  if (code === "RECORDING_CS2_EXITED" || /^cs2_exited_unexpectedly\b/.test(error)) return t("queue.errorCs2Exited");
  if (error.includes("saving it to the library failed")) return t("queue.errorLibrary");
  const segment = failedSegment(result);
  const match = text => OBS_ERROR_RULES.find(([pattern]) => pattern.test(text))?.[1];
  const reason = match(error) || match(String(segment?.error || "").toLowerCase());
  if (reason) return t("queue.error" + reason);
  if (segment?.status === "spec_failed") return t("queue.errorPerspective");
  if (segment?.status === "voice_filter_failed") return t("queue.errorVoiceFilter");
  if (segment?.status === "seek_failed") return t("queue.errorDemoSeek");
  if (segment?.status === "silent_resume_failed") return t("queue.errorDemoControl");
  if (code === "RECORDING_OBS_CONNECT_FAIL") return t("queue.errorObsConnection");
  if (code === "RECORDING_GSI_NOT_READY" || code === "RECORDING_CONTROLLER_NOT_READY") return t("queue.errorObsWait");
  if (/\bobs\b/.test(error)) return t("queue.errorObsControl");
  return t("queue.errorUnknown");
}

export function recordingFailureText(result, t, short = false) {
  const method = "OBS";
  const segment = failedSegment(result);
  const index = segment?.segment_index;
  const parts = [method];
  if (Number.isInteger(index) && index >= 0) {
    const plan = result.planned_segments?.find(s => s.segment_index === index);
    if (Number.isInteger(plan?.round) && plan.round > 0) {
      parts.push(t("queue.failureRound", { n: plan.round }));
    }
    parts.push(t("queue.failureSegment", { n: index + 1 }));
  }
  const message = recordingErrorMessage(result, t);
  return parts.join(" · ") + " — " + (short ? message.match(/^.*?[。.!?](?=\s|$|[\u4e00-\u9fff])/u)?.[0] || message : message);
}
