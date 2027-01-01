import { useId, useRef, useState } from "react";
import { Globe2, Layers } from "lucide-react";
import { useT } from "../i18n/useT.js";
import { useRecordingQueue } from "../stores/recordingQueueStore.js";
import { normalizeMapKey } from "../utils/recordingMapOverrides.js";
import { readScene } from "../utils/recordingMapAppearance.js";
import { SCENE_MAPS, mapSupportsAppearance } from "../utils/mapSceneSupport.js";
import { useMapFxAccess } from "./MapFxStatus.jsx";

const original = { recording_weather_effect: "default", recording_map_material: "default" };
const shortName = id => id[3].toUpperCase() + id.slice(4);
const isOriginal = settings => settings?.recording_weather_effect === "default"
  && settings.recording_map_material === "default";

function MapLabel({ item }) {
  return <span className="mapfx-map-label">
    <span>{item.name}</span>
    <small data-custom={item.custom}>{item.status}</small>
  </span>;
}

function BatchPicker({ id, source, targets, onApply, onCancel, disabled }) {
  const t = useT();
  const [selected, setSelected] = useState([]);
  const eligible = targets.filter(item => !item.disabled);
  const picked = eligible.filter(item => selected.includes(item.value));
  const replacing = picked.filter(item => item.custom);
  const all = picked.length === eligible.length;
  const canApply = !disabled && picked.length > 0;
  return <div id={id} className="mapfx-batch" role="group" aria-label={t("record.mapScope.batch")}
    onKeyDown={event => {
      if (event.key === "Escape") {
        event.stopPropagation();
        onCancel();
      }
    }}>
    <div className="mapfx-scope-line">
      <strong>{t("record.mapScope.applyFrom", { source })}</strong>
      <button type="button" className="mapfx-text-action" disabled={disabled || !eligible.length}
        onClick={() => setSelected(all ? [] : eligible.map(item => item.value))}>
        {t(all ? "record.mapScope.clear" : "record.mapScope.selectAll")}
      </button>
    </div>
    <div className="mapfx-targets">
      {targets.map(item => {
        const checked = selected.includes(item.value) && !item.disabled;
        return <label key={item.value} data-selected={checked} title={item.disabled ? t("record.mapScope.incompatible") : item.label}>
          <input type="checkbox" checked={checked} disabled={disabled || item.disabled}
            aria-label={item.name} aria-description={item.status} onChange={() => setSelected(prev => checked
              ? prev.filter(key => key !== item.value) : [...prev, item.value])} />
          <MapLabel item={item} />
        </label>;
      })}
    </div>
    <p className="mapfx-batch-hint">{t("record.mapScope.batchHint")}</p>
    <div className="mapfx-scope-line">
      <span className="mapfx-overwrite" aria-live="polite">
        {replacing.length > 0 && t("record.mapScope.replaceHint", { maps: replacing.map(item => item.name).join(", ") })}
      </span>
      <button type="button" className="mapfx-text-action" onClick={onCancel}>{t("common.cancel")}</button>
      <button type="button" className="mapfx-map-action mapfx-apply" disabled={!canApply}
        onClick={() => canApply && onApply(picked.map(item => item.value))}>
        {replacing.length ? t("record.mapScope.overwrite") : t("record.mapScope.apply", { count: picked.length })}
      </button>
    </div>
  </div>;
}

// Navigation is read-only. The first edit snapshots the effective appearance in
// ExperimentalPovSection. In particular, an explicit original is not inheritance.
export default function RecordingMapScope({ map, onSelect, overrides, onChange, value, disabled }) {
  const t = useT();
  const { locked, sandSupported, soakedSupported, dynamicShadowsSupported } = useMapFxAccess();
  const queue = useRecordingQueue(state => state.queue);
  const batchId = useId();
  const batchButton = useRef(null);
  const [batchOpen, setBatchOpen] = useState(false);
  const queued = new Set(queue.map(item => normalizeMapKey(item.clipData?.map_name || item.clipData?.map || item.matchMeta?.map_name ||
    item.mapName || item.map_name) || "unknown"));
  const weather = value.recording_weather_effect;
  const finish = value.recording_map_material;
  const scene = readScene(weather);
  const unavailable = (locked && !isOriginal(value)) || (scene.light === "sand" && !sandSupported)
    || (scene.ground === "soaked" && !soakedSupported) || (scene.dynamicShadows && !dynamicShadowsSupported);
  // Saved presets and queue metadata can include maps without a full scene set.
  // Preserve those entries without making them selectable or including them in the count.
  const options = SCENE_MAPS.map(key => {
    const name = shortName(key);
    const custom = Object.hasOwn(overrides, key);
    const pinned = custom && isOriginal(overrides[key]);
    const status = !custom ? t("record.mapScope.following")
      : pinned ? t("record.mapScope.stock") : t("record.mapScope.custom");
    return {
      value: key, name, status, custom, pinned,
      label: [name, status, queued.has(key) && t("record.mapScope.queued")].filter(Boolean).join(" · "),
      disabled: !mapSupportsAppearance(key, weather, finish),
    };
  });
  const count = options.filter(item => item.custom).length;
  const current = options.find(item => item.value === map);
  const custom = current?.custom;
  const pinned = current?.pinned;
  const targets = options.filter(item => item.value !== map);
  const select = key => {
    setBatchOpen(false);
    onSelect(key);
  };
  const closeBatch = () => {
    setBatchOpen(false);
    batchButton.current?.focus();
  };
  const apply = maps => {
    const next = { ...overrides };
    for (const key of maps) next[key] = { ...value };
    onChange(next);
    closeBatch();
  };
  const summary = !map
    ? (count ? t("record.mapScope.count", { count }) : t("record.mapScope.allGlobal"))
    : pinned ? t("record.mapScope.pinned") : custom ? t("record.mapScope.independent") : t("record.mapScope.usingGlobal");
  return <div className="mapfx-scope">
    <div className="mapfx-map-tabs" role="group" aria-label={t("record.mapScope.target")}>
      <button type="button" disabled={disabled} aria-pressed={!map} onClick={() => select("")}>
        <Globe2 size={14} aria-hidden />{t("record.mapScope.global")}
      </button>
      {options.map(item =>
        <button key={item.value} type="button" aria-pressed={map === item.value} aria-label={item.name}
          aria-description={item.status} title={item.label} disabled={disabled} onClick={() => select(item.value)}>
          <MapLabel item={item} />
        </button>)}
    </div>
    <div className="mapfx-scope-line">
      <span className="mapfx-summary" aria-live="polite">{summary}</span>
      {map && custom && <button type="button" className="mapfx-text-action" disabled={disabled}
        onClick={() => {
          const next = { ...overrides };
          delete next[map];
          onChange(next);
          setBatchOpen(false);
        }}><Globe2 size={13} aria-hidden />{t("record.mapScope.restore")}</button>}
      {map && !pinned && <button type="button" className="mapfx-text-action" disabled={disabled}
        onClick={() => {
          onChange({ ...overrides, [map]: { ...original } });
          setBatchOpen(false);
        }}>{t("record.mapScope.original")}</button>}
      <button type="button" ref={batchButton} className="mapfx-map-action" aria-expanded={batchOpen}
        aria-controls={batchOpen ? batchId : undefined} disabled={disabled || unavailable}
        onClick={() => setBatchOpen(open => !open)}>
        <Layers size={14} aria-hidden />{t("record.mapScope.batch")}
      </button>
    </div>
    {batchOpen && <BatchPicker id={batchId} key={[map, weather, finish].join(":")}
      source={current?.name ?? t("record.mapScope.global")}
      targets={targets} disabled={disabled || unavailable} onApply={apply} onCancel={closeBatch} />}
  </div>;
}
