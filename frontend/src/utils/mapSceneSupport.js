// These are the maps with locally authored MapFX scenes. The recording preflight
// still checks the exact installed resources and the map read from each Demo.
export const SCENE_MAPS = [
  "de_dust2", "de_mirage", "de_inferno", "de_anubis", "de_ancient", "de_nuke", "de_cache",
];

export function sceneMapSupport(map) {
  const weather = !map || SCENE_MAPS.includes(map);
  return { weather, reflection: weather || map === "de_overpass" };
}

export function mapSupportsAppearance(map, weather, finish) {
  const support = sceneMapSupport(map);
  return (support.weather || weather === "default") && (support.reflection || finish === "default");
}
