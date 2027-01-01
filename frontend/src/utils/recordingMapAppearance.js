// Preserve old presets until edited. The versioned string fits existing preset,
// queue and playback fields, and leaves the finish and skybox independent.
const legacy = Object.freeze({
  default: "day.dry.000", rain: "rain.wet.100", snow: "snow.snow.010",
  night_storm: "night_storm.wet.101", downpour: "rain.wet.200",
  thunderstorm: "night_storm.wet.202", sleet: "rain.wet.110",
  blizzard: "snow.snow.020", thundersnow: "night_storm.wet.222",
});
const format = /^fx2\.(day|rain|snow|night_storm)\.(dry|wet|soaked|snow)\.([012])([012])([012])(\.dyn)?$/;
const sandId = "fx2.sand.dry.000";
function parseLayeredScene(value) {
  if (value === sandId) return { light: "sand", ground: "dry", rain: "0", snow: "0", bolt: "0" };
  const match = typeof value === "string" ? value.match(format) : null;
  if (!match) return null;
  const [, light, ground, rain, snow, bolt, dynamic] = match;
  // Only night lighting has a variant with dynamic character shadows.
  if (dynamic && light !== "night_storm") return null;
  return { light, ground, rain, snow, bolt, ...(dynamic ? { dynamicShadows: true } : {}) };
}
export const isLayeredScene = value => Boolean(parseLayeredScene(value));
export function readScene(value) {
  return parseLayeredScene(value)
    ?? parseLayeredScene("fx2." + (Object.hasOwn(legacy, value) ? legacy[value] : legacy.default));
}
export function writeScene({ light, ground, rain, snow, bolt, dynamicShadows }, legacyPack = false) {
  // Switching to sand clears incompatible layers in one edit, including night shadows.
  if (light === "sand") return sandId;
  const token = [light, ground, rain + snow + bolt].join(".");
  if (light === "night_storm" && dynamicShadows === true) return "fx2." + token + ".dyn";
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

// Automatic skies change with the lighting. Explicit skybox selections take precedence.
export function sceneSkyboxLabels(light, playback = false) {
  switch (light) {
    case "sand":
      return { defaultKey: "record.skyboxSandDefault", hintKey: "record.skyboxSandSelectable" };
    case "night_storm":
      return { defaultKey: "record.skyboxNightStormDefault", hintKey: "record.skyboxNightStormSelectable" };
    case "snow":
      return { defaultKey: "record.skyboxSnowDefault", hintKey: "record.skyboxSnowSelectable" };
    case "rain":
      return { defaultKey: "record.skyboxRainDefault", hintKey: playback ? "playDemo.skyboxRainSelectable" : "record.skyboxRainSelectable" };
    default:
      return { defaultKey: "record.skyboxDefault" };
  }
}
