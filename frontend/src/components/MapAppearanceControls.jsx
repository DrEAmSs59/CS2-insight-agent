import { useT } from "../i18n/useT.js";
import { SelectInput } from "../pages/settings/SettingsControls.jsx";
import { DEFAULT_RECORDING_SKYBOX } from "../utils/recordingSkybox.js";
import { RECORDING_WEATHER_EFFECT_OPTIONS } from "../utils/recordingWeatherEffect.js";

const weatherLabels = {
  default: "Default", rain: "Rain", snow: "Snow", night_storm: "NightStorm", downpour: "Downpour",
  thunderstorm: "Thunderstorm", sleet: "Sleet", blizzard: "Blizzard", thundersnow: "Thundersnow",
};

export default function MapAppearanceControls({ material, weather, onMaterialChange, onWeatherChange,
  onSkyboxChange, disabled, playback = false }) {
  const t = useT();
  return (
    <div className="flex flex-wrap items-center gap-2">
      <SelectInput ariaLabel={t(playback ? "playDemo.mapMaterialSelectLabel" : "record.mapMaterialSelectLabel")}
        value={material} disabled={disabled || !onMaterialChange} onChange={onMaterialChange}>
        <option value="default">{t("record.mapMaterialDefault")}</option>
        <option value="waxed_reflection">{t("record.mapMaterialWaxedReflection")}</option>
        <option value="waxed_reflection_strong">{t("record.mapMaterialWaxedStrong")}</option>
      </SelectInput>
      <SelectInput ariaLabel={t(playback ? "playDemo.weatherEffectSelectLabel" : "record.weatherEffectSelectLabel")}
        value={weather} disabled={disabled || !onWeatherChange}
        onChange={value => {
          onWeatherChange(value);
          if (value !== "default") onSkyboxChange?.(DEFAULT_RECORDING_SKYBOX);
        }}>
        {RECORDING_WEATHER_EFFECT_OPTIONS.map(value => (
          <option key={value} value={value}>{t(`record.weatherEffect${weatherLabels[value]}`)}</option>
        ))}
      </SelectInput>
    </div>
  );
}
