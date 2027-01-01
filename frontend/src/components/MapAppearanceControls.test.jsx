import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useLocaleStore } from "../i18n/localeStore.js";
import { readScene, writeScene } from "../utils/recordingMapAppearance.js";
import { isRecordingWeatherEffectId, RECORDING_WEATHER_EFFECT_OPTIONS } from "../utils/recordingWeatherEffect.js";
import MapAppearanceControls from "./MapAppearanceControls.jsx";

it.each(["zh", "en"])("edits rain and snow independently from the same settings in both views (%s)", locale => {
  useLocaleStore.getState().hydrate(locale);
  const change = vi.fn();
  const props = { material: "waxed_reflection", weather: "thundersnow", onWeatherChange: change };
  const { rerender } = render(<MapAppearanceControls {...props} />);
  const rain = locale === "zh" ? "降雨" : "Rain";
  const snow = locale === "zh" ? "降雪" : "Snow";
  const fields = screen.getAllByRole("combobox");
  expect(fields.map(f => f.value)).toEqual(["night_storm", "wet", "waxed_reflection", "2", "2", "2"]);
  expect(fields.map(f => f.textContent).join("")).not.toMatch(/record\.scene|\[Pro\]/);
  if (locale === "en") expect(fields.map(f => f.textContent).join("")).not.toMatch(/[\p{Script=Han}]/u);
  fireEvent.change(screen.getByRole("combobox", { name: rain }), { target: { value: "1" } });
  expect(change).toHaveBeenCalledWith("fx2.night_storm.wet.122");
  rerender(<MapAppearanceControls {...props} visual weather="fx2.night_storm.wet.122" />);
  expect(screen.queryAllByRole("combobox")).toHaveLength(0);
  const group = screen.getByRole("group", { name: snow });
  fireEvent.click(within(group).getAllByRole("button")[0]);
  expect(change).toHaveBeenLastCalledWith("fx2.night_storm.wet.102");
});

it("round trips every light, surface and particle setting and reads old IDs", () => {
  for (const id of RECORDING_WEATHER_EFFECT_OPTIONS) expect(readScene(writeScene(readScene(id)))).toEqual(readScene(id));
  for (const id of RECORDING_WEATHER_EFFECT_OPTIONS) expect(writeScene(readScene(id), true)).toBe(id);
  expect(writeScene(readScene("rain"))).toBe("fx2.rain.wet.100");
  const levels = ["0", "1", "2"];
  for (const light of ["day", "rain", "snow", "night_storm"])
    for (const ground of ["dry", "wet", "soaked", "snow"])
      for (const rain of levels) for (const snow of levels) for (const bolt of levels) {
        const scene = { light, ground, rain, snow, bolt };
        const id = writeScene(scene);
        expect(isRecordingWeatherEffectId(id)).toBe(true);
        expect(readScene(id)).toEqual(scene);
        const night = light === "night_storm";
        const dynamic = id + ".dyn";
        expect(isRecordingWeatherEffectId(dynamic)).toBe(night);
        expect(writeScene({ ...scene, dynamicShadows: true })).toBe(night ? dynamic : id);
        if (night) {
          expect(readScene(dynamic)).toEqual({ ...scene, dynamicShadows: true });
          expect(writeScene({ ...readScene(dynamic), dynamicShadows: false })).toBe(id);
        }
      }
  for (const id of ["fx2.day.dry.003", "fx2.day.dry.20", "fx2.other.snow.111", "../scene",
    "fx2.night_storm.dry.001.dyn.dyn", "fx2.night_storm.snow.123.dyn", "night_storm.dyn", "fx2.day.dry.000.dyn"])
    expect(isRecordingWeatherEffectId(id)).toBe(false);
});

it.each(["snow", "blizzard", "fx2.snow.wet.212"])("shows three lighting choices without overwriting %s", weather => {
  useLocaleStore.getState().hydrate("zh");
  const change = vi.fn();
  const props = { material: "default", weather, onWeatherChange: change };
  const { rerender } = render(<MapAppearanceControls {...props} />);
  const select = screen.getByRole("combobox", { name: "环境光照" });
  expect(Array.from(select.options, o => o.value)).toEqual(["day", "rain", "night_storm"]);
  expect(select.value).toBe("rain");
  rerender(<MapAppearanceControls {...props} visual />);
  const lighting = within(screen.getByRole("group", { name: "环境光照" }));
  expect(lighting.getAllByRole("button").map(b => b.textContent)).toEqual(["原版", "阴天", "夜景"]);
  fireEvent.click(lighting.getByRole("button", { name: "阴天", pressed: true }));
  expect(change).not.toHaveBeenCalled();
  fireEvent.click(within(screen.getByRole("group", { name: "降雪" })).getAllByRole("button")[0]);
  expect(change).toHaveBeenLastCalledWith(writeScene({ ...readScene(weather), snow: "0" }));
  fireEvent.click(lighting.getByRole("button", { name: "夜景" }));
  expect(change).toHaveBeenLastCalledWith(writeScene({ ...readScene(weather), light: "night_storm" }));
});

it("keeps overcast lighting independent of snow except on the original pack", () => {
  for (const [level, preset] of [["1", "snow"], ["2", "blizzard"]]) {
    const scene = { light: "rain", ground: "snow", rain: "0", snow: level, bolt: "0" };
    expect(writeScene(scene, true)).toBe(preset);
    expect(readScene(writeScene(scene))).toEqual(scene);
  }
});
