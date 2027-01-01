import { describe, expect, test } from "vitest";
import { RECORD_WARMUP_DEFAULT_OPTIONS } from "../components/RecordWarmupModal";
import { buildRecordingPresetFile, parseRecordingPresetFile } from "./recordingPresetJson";

const preset = {
  recording_global_pacing: { pre_first_sec: 2, default_victim_pov: true },
  default_record_warmup: { ...RECORD_WARMUP_DEFAULT_OPTIONS, aspect_ratio: "16:9", resolution_width: "1920", resolution_height: "1080" },
  cs2_extra_launch_args: "-fullscreen",
  record_inject_console_lines: "fps_max 0",
  obs_transition_enabled: true,
  obs_transition_name: "Fade",
  obs_transition_duration_ms: 200,
  experimental_pov_enabled: false,
  recording_skybox: "cartoon3",
  recording_map_material: "waxed_reflection",
  recording_weather_effect: "default",
};

describe("recording preset share JSON", () => {
  test("keeps original, night, and sand per map while still importing v8 globals", () => {
    const recording_map_overrides = {
      de_train: { recording_weather_effect: "default", recording_map_material: "default" },
      de_nuke: { recording_weather_effect: "fx2.sand.dry.000", recording_map_material: "default" },
      de_dust2: { recording_weather_effect: "fx2.night_storm.soaked.201.dyn", recording_map_material: "waxed_reflection" },
    };
    const settings = { ...preset, recording_map_overrides };
    const file = JSON.parse(JSON.stringify(buildRecordingPresetFile(settings)));
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS)).toEqual(settings);
    expect(parseRecordingPresetFile({ ...file, version: 8, preset }, RECORD_WARMUP_DEFAULT_OPTIONS)).toEqual(preset);
    file.preset.recording_map_overrides.de_train.recording_weather_effect = "fx2.day.dry.000.dyn";
    expect(() => parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS)).toThrow();
  });

  test.each(["fx2.night_storm.snow.212", "fx2.night_storm.snow.212.dyn", "fx2.rain.soaked.100",
    "fx2.day.soaked.000", "fx2.night_storm.soaked.212.dyn", "fx2.sand.dry.000"])("keeps all layers and the explicit sky for %s", weather => {
    const layered = { ...preset, recording_weather_effect: weather,
      recording_map_material: "waxed_reflection_strong" };
    const file = buildRecordingPresetFile(layered);
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS)).toEqual(layered);
  });

  test("preserves an explicit dynamic night during rain_puddles migration and rejects daytime shadows", () => {
    const weather = "fx2.night_storm.wet.101.dyn";
    const file = buildRecordingPresetFile({ ...preset, recording_weather_effect: weather, recording_map_material: "rain_puddles" });
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS)).toMatchObject({
      recording_map_material: "default", recording_weather_effect: weather,
    });
    file.preset.recording_weather_effect = "fx2.day.soaked.000";
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS).recording_weather_effect).toBe("fx2.day.soaked.000");
    file.preset.recording_weather_effect = "fx2.sand.dry.000";
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS).recording_weather_effect).toBe("fx2.sand.dry.000");
    file.preset.recording_weather_effect = "night_storm";
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS).recording_weather_effect).toBe("rain");
    file.preset.recording_map_material = "default";
    file.preset.recording_weather_effect = "fx2.day.wet.101.dyn";
    expect(() => parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS)).toThrow();
  });

  test("caps the old 20-second pre-roll while retaining the other imported parameters", () => {
    const file = buildRecordingPresetFile({ ...preset, recording_global_pacing: {
      pre_first_sec: 20, post_last_sec: 10, max_gap_sec: 2,
    } });
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS).recording_global_pacing)
      .toEqual({ pre_first_sec: 10, post_last_sec: 10, max_gap_sec: 2 });
  });

  test("round trips a valid preset", () => {
    const file = buildRecordingPresetFile(preset, "2026-07-03T00:00:00.000Z");
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS)).toEqual(preset);
  });

  test("rejects another file format", () => {
    expect(() => parseRecordingPresetFile({ format: "other", version: 1, preset }, RECORD_WARMUP_DEFAULT_OPTIONS)).toThrow();
  });

  test("rejects invalid values", () => {
    const file = buildRecordingPresetFile({ ...preset, recording_global_pacing: { pre_first_sec: -1 } });
    expect(() => parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS)).toThrow();
  });

  test("ignores retired OBS overlay fields in legacy presets", () => {
    const file = {
      ...buildRecordingPresetFile({
        ...preset,
        kb_overlay_enabled: true,
        kb_overlay_tick_offset: 12,
        kb_overlay_position: "weapon_right",
        kill_fx_enabled: true,
        kill_fx_tick_offset: -2,
      }),
      version: 4,
    };
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS))
      .toEqual(preset);
  });

  test("defaults legacy presets to the original map sky", () => {
    const { recording_skybox: _removed, ...legacyPreset } = preset;
    const file = { ...buildRecordingPresetFile(legacyPreset), version: 2 };
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS).recording_skybox).toBe("default");
  });

  test("defaults legacy presets to the original map material", () => {
    const { recording_map_material: _removed, ...legacyPreset } = preset;
    const file = { ...buildRecordingPresetFile(legacyPreset), version: 3 };
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS).recording_map_material)
      .toBe("default");
  });

  test("rejects an unknown map material", () => {
    const file = buildRecordingPresetFile({ ...preset, recording_map_material: "chrome" });
    expect(() => parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS)).toThrow();
  });

  test("rejects an unknown skybox", () => {
    const file = buildRecordingPresetFile({ ...preset, recording_skybox: "other" });
    expect(() => parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS)).toThrow();
  });

  test("preserves a custom skybox reference", () => {
    const customId = "custom:0123456789abcdef0123456789abcdef";
    const file = buildRecordingPresetFile({ ...preset, recording_skybox: customId });
    expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS).recording_skybox)
      .toBe(customId);
  });

  test("round trips the POV voice audience", () => {
    const next = {
      ...preset,
      default_record_warmup: {
        ...preset.default_record_warmup,
        pov_voice_mode: "enemy",
      },
    };
    expect(parseRecordingPresetFile(buildRecordingPresetFile(next), RECORD_WARMUP_DEFAULT_OPTIONS))
      .toEqual(next);
  });

  test("round trips the in-game input HUD recording defaults", () => {
    const next = {
      ...preset,
      default_record_warmup: {
        ...preset.default_record_warmup,
        input_hud_enabled: false,
        input_hud_position: "weapon_right",
        input_hud_display_mode: "active",
      },
    };
    expect(parseRecordingPresetFile(buildRecordingPresetFile(next), RECORD_WARMUP_DEFAULT_OPTIONS))
      .toEqual({
        ...next,
        default_record_warmup: {
          ...next.default_record_warmup,
          input_hud_display_mode: "hybrid",
        },
      });
  });

  test("rejects an unknown in-game input HUD display mode", () => {
    const next = {
      ...preset,
      default_record_warmup: {
        ...preset.default_record_warmup,
        input_hud_display_mode: "sometimes",
      },
    };
    expect(() => parseRecordingPresetFile(buildRecordingPresetFile(next), RECORD_WARMUP_DEFAULT_OPTIONS))
      .toThrow();
  });

  test("round trips the in-game input HUD overlay position", () => {
    const next = {
      ...preset,
      default_record_warmup: {
        ...preset.default_record_warmup,
        input_hud_enabled: true,
        input_hud_position: "minimap_below",
      },
    };
    expect(parseRecordingPresetFile(buildRecordingPresetFile(next), RECORD_WARMUP_DEFAULT_OPTIONS))
      .toEqual(next);
  });

  test("rejects an unknown in-game input HUD position", () => {
    const next = {
      ...preset,
      default_record_warmup: {
        ...preset.default_record_warmup,
        input_hud_position: "top_left",
      },
    };
    expect(() => parseRecordingPresetFile(buildRecordingPresetFile(next), RECORD_WARMUP_DEFAULT_OPTIONS))
      .toThrow();
  });

  test("migrates the legacy disabled voice switch", () => {
    const { pov_voice_mode: _removed, ...legacyWarmup } = preset.default_record_warmup;
    const next = {
      ...preset,
      default_record_warmup: {
        ...legacyWarmup,
        pov_voice_disabled: true,
      },
    };
    expect(parseRecordingPresetFile(buildRecordingPresetFile(next), RECORD_WARMUP_DEFAULT_OPTIONS)
      .default_record_warmup.pov_voice_mode).toBe("mute");
  });

  test("rejects an unknown POV voice audience", () => {
    const next = {
      ...preset,
      default_record_warmup: {
        ...preset.default_record_warmup,
        pov_voice_mode: "spectators",
      },
    };
    expect(() => parseRecordingPresetFile(buildRecordingPresetFile(next), RECORD_WARMUP_DEFAULT_OPTIONS))
      .toThrow();
  });

  test("normalizes legacy hidden-radar presets to the fixed visible radar", () => {
    const next = {
      ...preset,
      default_record_warmup: {
        ...preset.default_record_warmup,
        pov_radar_mode: -1,
      },
    };
    expect(parseRecordingPresetFile(buildRecordingPresetFile(next), RECORD_WARMUP_DEFAULT_OPTIONS)
      .default_record_warmup.pov_radar_mode).toBe(0);
  });
});


test("preserves a 150-second merge gap through Free preset export and import", () => {
  const file = buildRecordingPresetFile({ ...preset, recording_global_pacing: { max_gap_sec: 150 } });
  expect(parseRecordingPresetFile(file, RECORD_WARMUP_DEFAULT_OPTIONS).recording_global_pacing.max_gap_sec).toBe(150);
});
