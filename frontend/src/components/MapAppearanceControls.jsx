import { CloudRain, Snowflake, Zap, Layers, Sparkles, Sun, Check } from "lucide-react";
import { useT } from "../i18n/useT.js";
import { SelectInput } from "../pages/settings/SettingsControls.jsx";
import { readScene, writeScene } from "../utils/recordingMapAppearance.js";
import { SOLID_COLOR_RECORDING_SKYBOX_IDS } from "../utils/recordingSkybox.js";
import { useMapFxAccess } from "./MapFxStatus.jsx";
import "./MapAppearanceControls.css";

const levels = ["0", "1", "2"];
const groups = [
  ["light", Sun, ["day", "rain", "night_storm"]],
  ["ground", Layers, ["dry", "wet", "snow"]],
  ["finish", Sparkles, ["default", "waxed_reflection", "waxed_reflection_strong"]],
  ["rain", CloudRain, levels], ["snow", Snowflake, levels], ["bolt", Zap, levels],
];
export default function MapAppearanceControls({ material, weather, onMaterialChange, onWeatherChange,
  skybox, onSkyboxChange, disabled, visual = false }) {
  const t = useT();
  const { locked: packLocked, showNotice } = useMapFxAccess();
  const resetWeather = weather && weather !== "default" && onWeatherChange;
  const resetFinish = material && material !== "default" && onMaterialChange;
  const resetSky = SOLID_COLOR_RECORDING_SKYBOX_IDS.includes(skybox) && onSkyboxChange;
  const scene = readScene(weather);
  // Keep saved winter lighting intact when editing another layer.
  const selected = { ...scene, light: scene.light === "snow" ? "rain" : scene.light, finish: material };
  return <div className={"mapfx-editor " + (visual ? "mapfx-visual" : "mapfx-list")}>
    {showNotice && (resetWeather || resetFinish || resetSky) && (
      <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-cs2-text-secondary">
        <span>{t("record.scene.savedLocked")}</span>
        <button type="button" disabled={disabled}
          className="rounded border border-cs2-border px-2 py-1 text-cs2-accent disabled:opacity-50"
          onClick={() => {
            if (resetWeather) onWeatherChange("default");
            if (resetFinish) onMaterialChange("default");
            if (resetSky) onSkyboxChange("default");
          }}>{t("record.scene.reset")}</button>
      </div>
    )}
    <div className="mapfx-fields">
      {groups.map(([key, Icon, values]) => {
        const label = t("record.scene." + key);
        const value = selected[key];
        const locked = disabled || packLocked || !(key === "finish" ? onMaterialChange : onWeatherChange);
        const update = next => {
          if (next === value || locked) return;
          if (key === "finish") onMaterialChange(next);
          else onWeatherChange(writeScene({ ...scene, [key]: next }));
        };
        const options = values.map(id => ({ value: id, label: t("record.scene." +
          (values === levels ? "level" : key) + "." + id) }));
        return <div className={"mapfx-field mapfx-" + key} data-locked={packLocked || undefined} key={key}>
          <span className="mapfx-label"><Icon size={15} aria-hidden />{label}</span>
          {visual ? <div className="mapfx-strip" role="group" aria-label={label}>
            {options.map(option => {
              const thumb = key === "light" && (option.value === "day" ? "default" : option.value);
              const active = value === option.value;
              return <button key={option.value} type="button" disabled={locked} aria-pressed={active}
                onClick={() => update(option.value)}
                style={thumb ? { backgroundImage: "linear-gradient(transparent 15%, #0009 65%, #000d),url(/recording-preview/game-reference/" + thumb + "-world.webp)" } : undefined}>
                {option.label}{thumb && active && <Check size={15} aria-hidden />}
              </button>;
            })}
          </div> : <SelectInput ariaLabel={label} className="w-full" value={value} disabled={locked}
            onChange={update} options={options} />}
        </div>;
      })}
    </div>
  </div>;
}
