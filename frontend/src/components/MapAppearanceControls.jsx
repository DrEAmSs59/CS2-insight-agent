import { CloudRain, Snowflake, Zap, Layers, Sparkles, Sun, Check } from "lucide-react";
import { useT } from "../i18n/useT.js";
import { SelectInput } from "../pages/settings/SettingsControls.jsx";
import { readScene, writeScene } from "../utils/recordingMapAppearance.js";
import { useLegacyMapFxPack } from "./MapFxStatus.jsx";
import "./MapAppearanceControls.css";

const levels = ["0", "1", "2"];
const groups = [
  ["light", Sun, ["day", "rain", "night_storm"]],
  ["ground", Layers, ["dry", "wet", "snow"]],
  ["finish", Sparkles, ["default", "waxed_reflection", "waxed_reflection_strong"]],
  ["rain", CloudRain, levels], ["snow", Snowflake, levels], ["bolt", Zap, levels],
];
export default function MapAppearanceControls({ material, weather, onMaterialChange, onWeatherChange,
  disabled, visual = false }) {
  const t = useT();
  const legacyPack = useLegacyMapFxPack();
  const scene = readScene(weather);
  // Keep saved winter lighting intact when editing another layer.
  const selected = { ...scene, light: scene.light === "snow" ? "rain" : scene.light, finish: material };
  return <div className={"mapfx-editor " + (visual ? "mapfx-visual" : "mapfx-list")}>
    <div className="mapfx-fields">
      {groups.map(([key, Icon, values]) => {
        const label = t("record.scene." + key);
        const value = selected[key];
        const locked = disabled || !(key === "finish" ? onMaterialChange : onWeatherChange);
        const update = next => {
          if (next === value || locked) return;
          if (key === "finish") onMaterialChange(next);
          else onWeatherChange(writeScene({ ...scene, [key]: next }, legacyPack));
        };
        const options = values.map(id => ({ value: id, label: t("record.scene." +
          (values === levels ? "level" : key) + "." + id) }));
        return <div className={"mapfx-field mapfx-" + key} key={key}>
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
