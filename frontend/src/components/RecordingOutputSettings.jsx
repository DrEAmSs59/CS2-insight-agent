import RecordingOptionHelp from './RecordingOptionHelp.jsx';
import { useT } from '../i18n/useT.js';
import { NumberInput, Segmented, Switch, TextInput } from '../pages/settings/SettingsControls.jsx';

const AR_OPTIONS = [
  { ar: "4:3", sample: "1920×1440", tagKey: "record.arTag43" },
  { ar: "16:9", sample: "1920×1080", tagKey: "record.arTag169" },
  { ar: "16:10", sample: "1920×1200", tagKey: "record.arTag1610" },
];

// Shared output fields; the preview places this group beside the live image.
export default function RecordingOutputSettings({
  id,
  warmupOpts, patchWarmup, warmupResolutionError,
  obsTransEnabled, setObsTransEnabled, obsTransName, setObsTransName,
  obsTransDurationMs, setObsTransDurationMs, obsTransitionDefaultDuration = 100,
}) {
  const t = useT();
  return <section id={id} className="compact-output">
    <div className="compact-field"><RecordingOptionHelp label="画面比例">选择录制时的游戏画面比例，宽高需要与所选比例一致。选择跟随游戏并留空宽高，可沿用当前游戏设置。</RecordingOptionHelp><Segmented ariaLabel={t("record.warmupResAspectLabel")}
      value={warmupOpts.aspect_ratio || ''} onChange={aspect_ratio => patchWarmup({ aspect_ratio })}
      options={[{ value: '', label: t("settings.presetAspectFollow") }, ...AR_OPTIONS.map(p => ({ value: p.ar, label: p.ar, title: `${p.sample} · ${t(p.tagKey)}` }))]} /></div>
    <div className="compact-line"><RecordingOptionHelp label="分辨率">设置启动游戏时的宽度和高度；两项同时留空则沿用游戏当前分辨率。</RecordingOptionHelp><div className="compact-size">
      <TextInput ariaLabel={t("settings.presetResolutionWidth")} value={warmupOpts.resolution_width} placeholder="宽" mono
        onChange={resolution_width => patchWarmup({ resolution_width })} />
      <span>×</span><TextInput ariaLabel={t("settings.presetResolutionHeight")} value={warmupOpts.resolution_height} placeholder="高" mono
        onChange={resolution_height => patchWarmup({ resolution_height })} /></div></div>
    {warmupResolutionError && <p className="compact-error" role="alert">{warmupResolutionError}</p>}
    <details className="output-fold">
      <summary><RecordingOptionHelp label="OBS 转场">{t("settings.presetTransitionDesc")}。可选择淡入淡出、直切或滑动；关闭后不使用此转场设置。</RecordingOptionHelp><small>{obsTransEnabled ? `${t({ Fade: 'record.warmupObsFade', Cut: 'record.warmupObsCut', Swipe: 'record.warmupObsSwipe' }[obsTransName])} · ${obsTransDurationMs} ms` : '关闭'}</small></summary>
      <div className="compact-line"><span>启用转场</span><Switch ariaLabel={t("record.warmupObsEnable")} checked={obsTransEnabled} onChange={setObsTransEnabled} /></div>
      <Segmented ariaLabel={t("record.warmupSecObs")} value={obsTransName} disabled={!obsTransEnabled} onChange={setObsTransName}
        options={[{ value: 'Fade', label: t("record.warmupObsFade") }, { value: 'Cut', label: t("record.warmupObsCut") }, { value: 'Swipe', label: t("record.warmupObsSwipe") }]} />
      <div className="compact-line"><RecordingOptionHelp label="时长">设置 OBS 转场持续时间，单位为毫秒，可设置 0–2000。</RecordingOptionHelp><NumberInput ariaLabel={t("settings.presetTransitionDuration")} min={0} max={2000} step={50}
        unit={t("settings.unitMs")} value={obsTransDurationMs} defaultValue={obsTransitionDefaultDuration} disabled={!obsTransEnabled} onChange={n => setObsTransDurationMs(Number(n))} /></div>
    </details>
  </section>;
}
