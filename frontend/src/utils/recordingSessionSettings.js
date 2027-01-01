import { normalizeMapOverrides } from "./recordingMapOverrides.js";

export function recordingMapSettings(session) {
  const overrides = normalizeMapOverrides(session.recording_map_overrides);
  return {
    map_material: { id: session.recording_map_material },
    weather: { id: session.recording_weather_effect },
    ...(Object.keys(overrides).length ? { map_overrides: overrides } : {}),
  };
}
