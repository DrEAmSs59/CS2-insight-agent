import { describe, expect, it } from "vitest";
import { recordingErrorMessage } from "./recordingErrorMessages";

const messages = {
  "queue.errorCs2Exited": "CS2_EXITED",
  "queue.errorVoiceFilter": "VOICE_FILTER",
  "queue.errorObsConnection": "OBS_CONNECTION",
  "queue.errorObsControl": "OBS_CONTROL",
  "queue.errorPerspective": "PERSPECTIVE",
  "queue.errorDemoSeek": "DEMO_SEEK",
  "queue.errorDemoControl": "DEMO_CONTROL",
  "queue.errorUnknown": "UNKNOWN",
};
const t = (key) => messages[key] || key;

describe("recordingErrorMessage", () => {
  it.each([
    ["PauseRecord unconfirmed, fallback failed: StopRecord", "ObsPauseStop"],
    ["PauseRecord unconfirmed", "ObsPause"],
    ["ResumeRecord: expected state not observed", "ObsResume"],
    ["StartRecord failed", "ObsStart"],
    ["StopRecord finalization failed", "ObsStop"],
    ["OBS stopped without a confirmed output path", "ObsPath"],
    ["OBS is already recording", "ObsBusy"],
    ["demo_pause command not delivered", "DemoPause"],
  ])("explains %s", (error, key) => {
    expect(recordingErrorMessage({ error }, t)).toBe("queue.error" + key);
  });

  it.each([
    ["selection command not delivered", "SpecCommand"],
    ["no fresh player feedback", "SpecFeedback"],
    ["different player observed", "SpecDifferent"],
  ])("preserves the player check despite a generic OBS error: %s", (error, key) => {
    expect(recordingErrorMessage({
      error: "OBS failed", segment_results: [{ status: "spec_failed", error }],
    }, t)).toBe("queue.error" + key);
  });

  it("localizes the voice isolation failure shown after CS2 exits", () => {
    expect(recordingErrorMessage({
      error: "voice isolation failed before recording: voice mask injection returned false",
    }, t)).toBe("VOICE_FILTER");
  });

  it("uses the structured CS2 exit code when available", () => {
    expect(recordingErrorMessage({
      error: "cs2_exited_unexpectedly",
      error_code: "RECORDING_CS2_EXITED",
    }, t)).toBe("CS2_EXITED");
  });

  it("uses segment status when the request-level error is empty", () => {
    expect(recordingErrorMessage({
      error: null,
      segment_results: [{ status: "seek_failed", error: "internal detail" }],
    }, t)).toBe("DEMO_SEEK");
  });

  it("does not expose an unknown raw backend error", () => {
    expect(recordingErrorMessage({ error: "some internal english failure" }, t)).toBe("UNKNOWN");
  });
});
