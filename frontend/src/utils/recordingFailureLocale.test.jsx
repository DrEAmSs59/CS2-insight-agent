import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import en from "../i18n/dict/locales/en/recording.js";
import zh from "../i18n/dict/locales/zh/recording.js";
import { useLocaleStore } from "../i18n/localeStore.js";
import { recordingErrorMessage, recordingFailureText, obsConnectionMessage } from "./recordingErrorMessages.js";
import { formatRecordingApiError } from "./formatRecordingApiError.js";
import RecordingResultModal from "../components/recordingQueue/RecordingResultModal.jsx";

vi.mock("../api/api", () => ({
  default: { post: vi.fn(), patch: vi.fn() },
  getRecordedClipStreamUrl: vi.fn(),
}));

const cases = [
  ["errorObsLaunch","CS2 launch failed: window missing","obs"],
  ["errorObsConnection","Failed to connect to OBS","obs"],
  ["errorObsPassword","OBS: incorrect password","obs"],
  ["errorObsPrevious","Previous OBS stop is not confirmed","obs"],
  ["errorObsBusy","OBS is already recording","obs"],
  ["errorObsPicture","OBS game capture did not produce a video frame within 30s","obs"],
  ["errorObsStart","StartRecord: expected state not observed","obs"],
  ["errorSeekMismatch","Panorama READY tick 135 does not match 250","obs"],
  ["errorSpecDifferent","Panorama READY XUID 987 does not match target 123","obs"],
  ["errorBot","OBS READY 未确认目标身体，无法开始 BOT 接管录制","obs"],
  ["errorVoiceFilter","voice isolation failed before recording","obs"],
  ["errorReplayPending","timed out waiting for Panorama STARTED","obs"],
  ["errorObsStoppedEarly","PauseRecord unconfirmed; recording stopped between segments","obs"],
  ["errorObsResume","ResumeRecord: expected state not observed","obs"],
  ["errorEndTimeout","timed out waiting for Panorama ENDED","obs"],
  ["errorObsStop","StopRecord finalization failed","obs"],
  ["errorObsPath","OBS stopped without a confirmed output path","obs"],
  ["errorCs2Exited","cs2_exited_unexpectedly","obs"],
  ["errorRestore","restoration was not verified","obs"],
];

it.each(cases)("localizes %s without raw diagnostics", (key, error, capture_backend) => {
  const result = { error: error + " X:/private/demo.log", capture_backend };
  for (const catalog of [en, zh]) {
    const text = recordingErrorMessage(result, id => catalog[id]);
    expect(text).toBe(catalog["queue." + key]);
    expect(text.length).toBeGreaterThan(15);
    expect(text).not.toContain("private");
    if (catalog === en) expect(text).not.toMatch(/[\u4e00-\u9fff]/);
    else expect(text).toMatch(/[\u4e00-\u9fff]/);
  }
});

it("uses the terminal segment and keeps details out of a short toast", () => {
  const result = {
    error: "OBS failed",
    planned_segments: [{ segment_index: 2, round: 8 }],
    segment_results: [
      { status: "spec_failed", segment_index: 0, error: "different player observed" },
      { status: "spec_failed", segment_index: 2, error: "no fresh player feedback" },
    ],
  };
  const t = (key, args) => en[key].replace("{n}", args?.n);
  const short = recordingFailureText(result, t, true);
  expect(short).toContain("OBS · Round 8 · Clip 3");
  expect(short).toContain("No new player information");
  expect(recordingFailureText(result, t)).toContain("Wait for the replay");
  expect(short).not.toContain("Wait for the replay");
});

it("does not turn a connection error into a rejected password or leak a diagnostic", () => {
  const t = key => en[key];
  expect(obsConnectionMessage({ error: "password may be incorrect" }, t)).toBe(en["queue.errorObsConnection"]);
  expect(obsConnectionMessage({ error_code: "OBS_PASSWORD_REJECTED" }, t)).toBe(en["queue.errorObsPassword"]);
  const response = err => ({ response: { data: { detail: { code: "RECORDING_FAILED", params: { err } } } } });
  expect(formatRecordingApiError(response("OBS game capture did not produce a video frame"), t))
    .toBe(en["queue.errorObsPicture"]);
  expect(formatRecordingApiError(response("X:/private/demo.log"), t)).toBe(en["queue.errorUnknown"]);
});

it.each(["zh", "en"])("shows the method, round, clip and action in the real results dialog (%s)", locale => {
  useLocaleStore.getState().hydrate(locale);
  const result = {
    request_id: "case", success: false, error: "spec verify failed: no fresh player feedback",
    segment_results: [{ status: "spec_failed", segment_index: 1 }],
    planned_segments: [{ segment_index: 1, round: 8 }],
  };
  render(<RecordingResultModal open results={[result]} onClose={vi.fn()} onClearQueue={vi.fn()} />);
  expect(screen.getByText(locale === "en" ? /Recording Results/ : /录制结果/)).toBeTruthy();
  const item = screen.getByText(locale === "en" ? /No new player information/ : /一直没收到新的玩家信息/);
  expect(item.textContent).toContain(locale === "en" ? "OBS · Round 8 · Clip 2" : "OBS · 第 8 回合 · 第 2 段");
  expect(item.textContent).not.toContain("spec verify");
});

it("keeps not-started rows separate from failures and cancellations", () => {
  useLocaleStore.getState().hydrate("en");
  const results = [
    { request_id: "one", success: false, error: "no fresh player feedback" },
    { request_id: "two", success: false, error_code: "RECORDING_NOT_STARTED" },
    { request_id: "three", success: false, error_code: "RECORDING_ABORTED" },
  ];
  render(<RecordingResultModal open results={results} onClose={vi.fn()} onClearQueue={vi.fn()} />);
  expect(screen.getByText("Not started 1")).toBeTruthy();
  expect(screen.getByText("Not started")).toBeTruthy();
  expect(screen.getByText("Cancelled")).toBeTruthy();
  expect(screen.queryByText(en["queue.modalFailed"].replace("{n}", "2"))).toBeNull();
});
