import { useId } from "react";
import { CloudRain, Snowflake, Zap, Layers, Sparkles, Sun, Check } from "lucide-react";
import { useT } from "../i18n/useT.js";
import { SelectInput, Switch } from "../pages/settings/SettingsControls.jsx";
import { readScene, writeScene } from "../utils/recordingMapAppearance.js";
import { REFERENCE_ASSETS, sandPreviewHaze } from "../features/recording-preview/sceneReferences.js";
import { sceneMapSupport } from "../utils/mapSceneSupport.js";
import { SOLID_COLOR_RECORDING_SKYBOX_IDS } from "../utils/recordingSkybox.js";
import { useMapFxAccess } from "./MapFxStatus.jsx";
import "./MapAppearanceControls.css";

const levels = ["0", "1", "2"];
const groups = [
  ["light", Sun, ["day", "rain", "night_storm"]],
  ["ground", Layers, ["dry", "wet", "soaked", "snow"]],
  ["finish", Sparkles, ["default", "waxed_reflection", "waxed_reflection_strong"]],
  ["rain", CloudRain, levels], ["snow", Snowflake, levels], ["bolt", Zap, levels],
];

function lightThumbnail(light, map) {
  const image = light === "day" || light === "sand" ? "default" : light;
  const haze = light === "sand" ? sandPreviewHaze(map) + "," : "";
  return "linear-gradient(transparent 15%, #0009 65%, #000d)," + haze
    + "url(" + REFERENCE_ASSETS + image + "-world.webp)";
}

export default function MapAppearanceControls({ material, weather, onMaterialChange, onWeatherChange,
  skybox, onSkyboxChange, disabled, visual = false, map = "", playback = false }) {
  const t = useT();
  const { locked: packLocked, showNotice, dynamicShadowsSupported, soakedSupported,
    soakedUnavailable, sandSupported } = useMapFxAccess();
  const dynamicHintId = useId();
  const support = sceneMapSupport(map);
  const restricted = !support.weather;
  const resetWeather = weather && weather !== "default" && onWeatherChange;
  const resetFinish = material && material !== "default" && onMaterialChange;
  const resetSky = SOLID_COLOR_RECORDING_SKYBOX_IDS.includes(skybox) && onSkyboxChange;
  const scene = readScene(weather);
  const night = scene.light === "night_storm";
  const sand = scene.light === "sand";
  // Even if the pack was removed, users must be able to uncheck a saved choice.
  const dynamicDisabled = disabled || !onWeatherChange || (!scene.dynamicShadows && (!dynamicShadowsSupported || restricted));
  // Keep saved winter lighting intact when editing another layer.
  const selected = { ...scene, light: scene.light === "snow" ? "rain" : scene.light, finish: material };
  return <div className={"mapfx-editor " + (visual ? "mapfx-visual" : "mapfx-list")}>
    {restricted && <p className="mb-2 text-xs text-cs2-amber-on-surface">
      {map === "unknown" ? t("record.mapQueue.unknownMap") :
        t(support.reflection ? "record.mapScope.waxOnly" : "record.mapScope.unsupported", { map })}
      {playback && !showNotice && (resetWeather || (resetFinish && !support.reflection)) &&
        <button type="button" className="ml-2 underline" disabled={disabled} onClick={() => {
          if (resetWeather) onWeatherChange("default");
          if (resetFinish && !support.reflection) onMaterialChange("default");
        }}>{t("record.scene.reset")}</button>}
    </p>}
    {showNotice && (!map || playback) && (resetWeather || resetFinish || resetSky) && (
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
      {groups.map(([key, Icon, choices]) => {
        if (sand && key !== "light" && key !== "finish") return null;
        const values = key === "light" && (sandSupported || sand) ? [...choices, "sand"] : choices;
        const label = t(`record.scene.${key}`);
        const value = selected[key];
        // Even after a pack change, a saved full-scene film can be removed
        // without overwriting the other weather, lighting or finish settings.
        const recoverSurface = showNotice && key === "ground" && value === "soaked";
        const recoverSand = showNotice && key === "light" && sand;
        const packBlocked = packLocked && !recoverSurface && !recoverSand;
        const mapBlocked = key === "finish" ? !support.reflection : !support.weather;
        const locked = disabled || packBlocked || (mapBlocked && value === choices[0])
          || !(key === "finish" ? onMaterialChange : onWeatherChange);
        const unavailable = id => (mapBlocked && id !== choices[0])
          || (key === "ground" && id === "soaked" && !soakedSupported)
          || (key === "light" && id === "sand" && !sandSupported)
          || (recoverSand && id !== "day")
          || (recoverSurface && id !== "dry" && id !== "wet");
        const update = next => {
          if (next === value || locked || unavailable(next)) return;
          if (key === "finish") onMaterialChange(next);
          else onWeatherChange(writeScene({ ...scene, [key]: next }));
        };
        const options = values.map(id => ({
          value: id, disabled: unavailable(id), label: t(`record.scene.${values === levels ? "level" : key}.${id}`),
        }));
        return <div className={"mapfx-field mapfx-" + key} data-locked={packBlocked || mapBlocked || undefined} key={key}>
          <span className="mapfx-label"><Icon size={15} aria-hidden />{label}</span>
          {visual ? <div className="mapfx-strip" role="group" aria-label={label}>
            {options.map(option => {
              const thumb = key === "light" && lightThumbnail(option.value, map);
              const active = value === option.value;
              return <button key={option.value} type="button" disabled={locked || option.disabled} aria-pressed={active}
                onClick={() => update(option.value)}
                style={thumb ? { backgroundImage: thumb } : undefined}>
                {option.label}{thumb && active && <Check size={15} aria-hidden />}
              </button>;
            })}
          </div> : <SelectInput ariaLabel={label} className="w-full" value={value} disabled={locked}
            onChange={update} options={options} />}
        </div>;
      })}
    </div>
    {restricted ? null : sand ? (!packLocked || showNotice) && (
      <p className={"mt-2 text-xs leading-relaxed " + (sandSupported ? "text-cs2-text-secondary" : "text-cs2-accent")}>
        {t(sandSupported ? "record.scene.sandHint" : "record.scene.sandUnavailable")}
      </p>
    ) : soakedSupported ? <p className="mt-2 text-xs leading-relaxed text-cs2-text-secondary">
      {t("record.scene.soakedHint")}
    </p> : (soakedUnavailable || (showNotice && scene.ground === "soaked")) && (
      <p className="mt-2 text-xs leading-relaxed text-cs2-accent">{t("record.scene.soakedUnavailable")}</p>
    )}
    {night && (
      <div className="mt-3 flex items-center justify-between gap-4 border-t border-cs2-border pt-3 text-xs">
        <div>
          <div className="font-medium text-cs2-text-primary">{t("record.scene.dynamicShadows")}</div>
          <div id={dynamicHintId} className="mt-1 leading-relaxed text-cs2-text-secondary">
            {t("record.scene.dynamicHint")}
            {!packLocked && !dynamicShadowsSupported &&
              <p className="text-cs2-accent">{t("record.scene.dynamicUnavailable")}</p>}
          </div>
        </div>
        <Switch checked={scene.dynamicShadows} disabled={dynamicDisabled}
          ariaLabel={t("record.scene.dynamicShadows")} ariaDescribedBy={dynamicHintId}
          onChange={dynamicShadows => onWeatherChange(writeScene({ ...scene, dynamicShadows }))} />
      </div>
    )}
  </div>;
}
