import { expect, it } from "vitest";
import { weatherEnvironment } from "./recordingMapAppearance.js";

it.each([
  ["sleet", "rain"], ["blizzard", "snow"], ["thunderstorm", "night_storm"], ["thundersnow", "night_storm"],
  ["snow", "snow"], ["rain", "rain"], ["night_storm", "night_storm"], ["default", "default"],
])("uses the matching sky and lighting for %s", (weather, environment) => {
  expect(weatherEnvironment(weather)).toBe(environment);
});
