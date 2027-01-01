import { describe, expect, it } from "vitest";
import { normalizeMapKey, normalizeMapOverrides, resolveMapAppearance } from "./recordingMapOverrides.js";
import { splitRecordWarmupConfirmPayload } from "./warmupDefaults.js";

const original = { recording_weather_effect: "default", recording_map_material: "default" };
const night = { recording_weather_effect: "fx2.night_storm.soaked.201.dyn", recording_map_material: "waxed_reflection" };
const sand = { ...original, recording_weather_effect: "fx2.sand.dry.000" };

describe("recording scene overrides", () => {
  it.each([
    ["Dust2", "de_dust2"], ["maps\\DE_NUKE.VPK", "de_nuke"], ["workshop/1234/cs_office.bsp", "cs_office"],
    ["ar_baggage", "ar_baggage"], ["unknown", "unknown"], ["", ""], [null, ""], ["__proto__", ""],
  ])("normalizes %s for preset and Demo matching", (value, key) => {
    expect(normalizeMapKey(value)).toBe(key);
  });

  it("resolves complete snapshots without leaking from adjacent tasks or replacing explicit originals", () => {
    const preset = { ...night, recording_map_overrides: { de_train: original, de_nuke: sand } };
    expect(["Dust2", "train", "de_dust2", "de_nuke", "de_train"].map(map => resolveMapAppearance(preset, map)))
      .toEqual([night, original, night, sand, original]);
    const edited = { ...preset, recording_weather_effect: "fx2.rain.dry.000" };
    expect(resolveMapAppearance(edited, "de_train")).toEqual(original);
    expect(resolveMapAppearance(edited, "dust2").recording_weather_effect).toBe("fx2.rain.dry.000");
    expect(resolveMapAppearance({ ...edited, recording_map_overrides: {} }, "train").recording_weather_effect)
      .toBe("fx2.rain.dry.000");
    expect(resolveMapAppearance({}, "train")).toEqual(original);
  });

  it("copies map settings into the session without adding them to the warmup commands", () => {
    const overrides = { NUKE: { ...sand } };
    const { session, warmupForApi } = splitRecordWarmupConfirmPayload({ ...night, recording_map_overrides: overrides });
    expect(session.recording_map_overrides).toEqual({ de_nuke: sand });
    expect(warmupForApi).not.toHaveProperty("recording_map_overrides");
    session.recording_map_overrides.de_nuke.recording_weather_effect = "default";
    expect(overrides.NUKE).toEqual(sand);
  });

  it("rejects duplicate aliases and skips invalid local settings instead of enabling day shadows", () => {
    expect(() => normalizeMapOverrides({ train: night, de_train: original }, { strict: true })).toThrow();
    expect(normalizeMapOverrides({ train: night, dust2: { ...night, recording_weather_effect: "fx2.day.dry.000.dyn" } }))
      .toEqual({ de_train: night });
  });
});
