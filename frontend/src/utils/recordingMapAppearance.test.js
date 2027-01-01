import { expect, it } from "vitest";
import { isLayeredScene, readScene, weatherEnvironment, writeScene } from "./recordingMapAppearance.js";

it.each([
  ["sleet", "rain"], ["blizzard", "snow"], ["thunderstorm", "night_storm"], ["thundersnow", "night_storm"],
  ["snow", "snow"], ["rain", "rain"], ["night_storm", "night_storm"], ["default", "default"],
])("uses the matching sky and lighting for %s", (weather, environment) => {
  expect(weatherEnvironment(weather)).toBe(environment);
});

it("switches to dry sand in one edit, without carrying over night shadows or precipitation", () => {
  const id = "fx2.sand.dry.000";
  expect(writeScene({ ...readScene("fx2.night_storm.soaked.212.dyn"), light: "sand" })).toBe(id);
  expect(isLayeredScene(id)).toBe(true);
  expect(readScene(id)).toEqual({ light: "sand", ground: "dry", rain: "0", snow: "0", bolt: "0" });
  expect(weatherEnvironment(id)).toBe("sand");
  expect(writeScene({ ...readScene(id), light: "night_storm" })).toBe("fx2.night_storm.dry.000");
});

it.each(["sand", "fx2.sand.wet.000", "fx2.sand.soaked.000", "fx2.sand.snow.000",
  "fx2.sand.dry.100", "fx2.sand.dry.010", "fx2.sand.dry.001", "fx2.sand.dry.000.dyn"])(
  "rejects unsupported sand settings %s", id => expect(isLayeredScene(id)).toBe(false),
);
