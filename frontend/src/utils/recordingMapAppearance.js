// Preserve old presets until edited. The versioned string fits existing preset,
// queue and playback fields, and leaves the finish and skybox independent.
const legacy = Object.freeze({
  default: "day.dry.000", rain: "rain.wet.100", snow: "snow.snow.010",
  night_storm: "night_storm.wet.101", downpour: "rain.wet.200",
  thunderstorm: "night_storm.wet.202", sleet: "rain.wet.110",
  blizzard: "snow.snow.020", thundersnow: "night_storm.wet.222",
});
const format = /^fx2\.(day|rain|snow|night_storm)\.(dry|wet|snow)\.([012])([012])([012])$/;
export const isLayeredScene = value => typeof value === "string" && format.test(value);
export function readScene(value) {
  const token = isLayeredScene(value) ? value
    : "fx2." + (Object.hasOwn(legacy, value) ? legacy[value] : legacy.default);
  const [, light, ground, rain, snow, bolt] = token.match(format);
  return { light, ground, rain, snow, bolt };
}
export function writeScene({ light, ground, rain, snow, bolt }, legacyPack = false) {
  const token = [light, ground, rain + snow + bolt].join(".");
  if (token === legacy.default) return "default";
  // A new edit must not silently switch back to a coupled legacy emitter
  // merely because the last click happens to match a former preset.
  if (legacyPack) {
    // The original pack only supplies these two snowy overcast combinations.
    if (token === "rain.snow.010") return "snow";
    if (token === "rain.snow.020") return "blizzard";
    const compatible = Object.keys(legacy).find(id => legacy[id] === token);
    if (compatible) return compatible;
  }
  return "fx2." + token;
}
export function weatherEnvironment(weather) {
  const { light } = readScene(weather);
  return light === "day" ? "default" : light;
}
