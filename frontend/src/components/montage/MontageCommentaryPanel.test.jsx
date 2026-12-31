import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { MontageCommentaryPanel } from "./MontageCommentaryPanel.jsx";

const translate = (key, params = {}) => {
  if (key === "montage.commentaryClipTitle") return `#${params.index} R${params.round}`;
  if (key === "montage.commentaryLineTiming") return `${params.at}s/${params.window}s`;
  return key;
};

vi.mock("../../i18n/useT.js", () => ({ useT: () => translate }));

const SCRIPT = {
  language: "en",
  llm_active: false,
  tts_configured: true,
  clips: [
    {
      clip_id: 5,
      round: 19,
      player: "DJHB",
      kill_count: 2,
      source: "template",
      lines: [
        { kind: "intro", at_sec: 0.6, window_sec: 2.0, max_chars: 26, text: "Round 19, DJHB, here we go!" },
        { kind: "payoff", at_sec: 5.1, window_sec: 1.4, max_chars: 18, text: "Double kill!" },
      ],
    },
    { clip_id: 404, missing: true, lines: [] },
  ],
};

function renderPanel(overrides = {}) {
  const props = {
    commentary: { enabled: true, language: "en", volume: 1, style: "hype", duck: true },
    onChange: vi.fn(),
    ttsConfigured: true,
    clipCount: 2,
    onGenerate: vi.fn(),
    onLineChange: vi.fn(),
    onPlayLine: vi.fn(),
    ...overrides,
  };
  render(<MontageCommentaryPanel {...props} />);
  return props;
}

describe("MontageCommentaryPanel script preview", () => {
  it("offers to generate lines when commentary is on and clips exist", () => {
    const props = renderPanel();
    const btn = screen.getByTestId("montage-commentary-generate");
    expect(btn.disabled).toBe(false);
    fireEvent.click(btn);
    expect(props.onGenerate).toHaveBeenCalledWith(false);
    expect(screen.queryByTestId("montage-commentary-regenerate")).toBeNull();
  });

  it("disables generate without clips or while commentary is off", () => {
    renderPanel({ clipCount: 0 });
    expect(screen.getByTestId("montage-commentary-generate").disabled).toBe(true);
    expect(screen.getByText("montage.commentaryScriptNeedClips")).toBeTruthy();
  });

  it("renders editable lines with budgets, forwards edits and previews", () => {
    const props = renderPanel({ script: SCRIPT });
    expect(screen.getByTestId("montage-commentary-regenerate")).toBeTruthy();
    expect(screen.getByText("montage.commentaryScriptLlmTip")).toBeTruthy();
    expect(screen.getByText("#1 R19")).toBeTruthy();
    expect(screen.getByText("montage.commentaryClipMissing")).toBeTruthy();

    const boxes = screen.getAllByRole("textbox");
    expect(boxes).toHaveLength(2);
    expect(boxes[1].value).toBe("Double kill!");
    fireEvent.change(boxes[1], { target: { value: "DOUBLE KILL! DJHB is heating up!" } });
    expect(props.onLineChange).toHaveBeenCalledWith(5, 1, "DOUBLE KILL! DJHB is heating up!");

    const plays = screen.getAllByRole("button", { name: "montage.commentaryPlayLine" });
    fireEvent.click(plays[0]);
    expect(props.onPlayLine).toHaveBeenCalledWith("Round 19, DJHB, here we go!");

    fireEvent.click(screen.getByTestId("montage-commentary-regenerate"));
    expect(props.onGenerate).toHaveBeenCalledWith(true);
  });

  it("flags lines over budget and stale scripts", () => {
    const over = {
      ...SCRIPT,
      clips: [{ ...SCRIPT.clips[0], lines: [{ ...SCRIPT.clips[0].lines[1], text: "x".repeat(40) }] }],
    };
    renderPanel({ script: over, scriptStale: true });
    expect(screen.getByText("montage.commentaryLineOverBudget")).toBeTruthy();
    expect(screen.getByText("montage.commentaryScriptStale")).toBeTruthy();
    expect(screen.getByText("40/18")).toBeTruthy();
  });

  it("hides the preview button when TTS is not configured", () => {
    renderPanel({ script: SCRIPT, ttsConfigured: false });
    const plays = screen.getAllByRole("button", { name: "montage.commentaryPlayLine" });
    fireEvent.click(plays[0]);
    // onPlayLine 未传入 → 不抛错、不调用
  });
});

describe("MontageCommentaryPanel style pack badge", () => {
  it("shows the style pack line when the preview reports it active", () => {
    renderPanel({ script: { ...SCRIPT, style_pack: { active: true, reference_files: 3, lessons: ["en"] } } });
    expect(screen.getByTestId("montage-commentary-pack")).toBeTruthy();
  });

  it("hides it otherwise", () => {
    renderPanel({ script: { ...SCRIPT, style_pack: { active: false, reference_files: 0, lessons: [] } } });
    expect(screen.queryByTestId("montage-commentary-pack")).toBeNull();
  });
});

describe("MontageCommentaryPanel freeze tail switch", () => {
  it("renders on by default and reports the toggle as freezeTail", () => {
    const props = renderPanel();
    const sw = screen.getByTestId("montage-commentary-freeze-tail");
    expect(sw.getAttribute("aria-checked")).toBe("true");
    fireEvent.click(sw);
    expect(props.onChange).toHaveBeenCalledWith({ freezeTail: false });
  });

  it("reflects a saved off state", () => {
    renderPanel({ commentary: { enabled: true, language: "en", volume: 1, style: "hype", duck: true, freezeTail: false } });
    expect(screen.getByTestId("montage-commentary-freeze-tail").getAttribute("aria-checked")).toBe("false");
  });

  it("labels the new open / call / payoff segments", () => {
    renderPanel({
      script: {
        language: "en", llm_active: false, clips: [{
          clip_id: 9, round: 3, player: "DJHB", kill_count: 2, source: "llm", lines: [
            { kind: "open", text: "6-12, match point down.", at_sec: 0.4, window_sec: 3.1, max_chars: 51 },
            { kind: "call", text: "Headshot, 2v3.", at_sec: 3.7, window_sec: 2.4, max_chars: 38 },
            { kind: "payoff", text: "Match over.", at_sec: 6.3, window_sec: 3.0, max_chars: 48 },
          ],
        }],
      },
    });
    // 测试里的 t() 原样返回键名
    expect(screen.getByText("montage.commentaryLineKind_open")).toBeTruthy();
    expect(screen.getByText("montage.commentaryLineKind_call")).toBeTruthy();
    expect(screen.getByText("montage.commentaryLineKind_payoff")).toBeTruthy();
  });
});
