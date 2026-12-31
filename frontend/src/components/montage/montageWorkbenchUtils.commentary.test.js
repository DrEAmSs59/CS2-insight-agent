import { describe, expect, it } from "vitest";
import { DEFAULT_COMMENTARY, normalizeCommentary, ttsLooksConfigured } from "./montageWorkbenchUtils.js";

describe("normalizeCommentary", () => {
  it("returns defaults for missing or malformed input", () => {
    expect(normalizeCommentary(null)).toEqual({ ...DEFAULT_COMMENTARY });
    expect(normalizeCommentary("nope")).toEqual({ ...DEFAULT_COMMENTARY });
  });

  it("keeps valid values and clamps volume", () => {
    expect(normalizeCommentary({ enabled: 1, language: "en", volume: 3, style: "analyst", duck: false })).toEqual({
      enabled: true,
      language: "en",
      volume: 2,
      style: "analyst",
      duck: false,
      freezeTail: true,
    });
  });

  it("falls back for unknown language / style and non-numeric volume", () => {
    const out = normalizeCommentary({ language: "fr", style: "x", volume: "loud" });
    expect(out.language).toBe("auto");
    expect(out.style).toBe("hype");
    expect(out.volume).toBe(1);
    expect(out.duck).toBe(true);
    expect(out.freezeTail).toBe(true);
  });

  it("maps the saved freeze_tail_sec seconds back to the switch", () => {
    expect(normalizeCommentary({ freeze_tail_sec: 0 }).freezeTail).toBe(false);
    expect(normalizeCommentary({ freeze_tail_sec: 3 }).freezeTail).toBe(true);
    expect(normalizeCommentary({ freezeTail: false, freeze_tail_sec: 3 }).freezeTail).toBe(false);
  });
});

describe("ttsLooksConfigured", () => {
  it("requires a base url", () => {
    expect(ttsLooksConfigured(undefined)).toBe(false);
    expect(ttsLooksConfigured({ base_url: "   " })).toBe(false);
  });

  it("accepts a saved key (masked or not) on remote hosts", () => {
    expect(ttsLooksConfigured({ base_url: "https://api.openai.com/v1" })).toBe(false);
    expect(ttsLooksConfigured({ base_url: "https://api.openai.com/v1", api_key: "****abcd" })).toBe(true);
  });

  it("accepts local endpoints without a key", () => {
    expect(ttsLooksConfigured({ base_url: "http://127.0.0.1:8000/v1" })).toBe(true);
    expect(ttsLooksConfigured({ base_url: "http://localhost:8000/v1" })).toBe(true);
    expect(ttsLooksConfigured({ base_url: "localhost:8000/v1" })).toBe(true);
    expect(ttsLooksConfigured({ base_url: "http://192.168.1.5:8000/v1" })).toBe(false);
  });
});
