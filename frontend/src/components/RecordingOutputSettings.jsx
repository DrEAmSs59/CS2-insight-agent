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
    <div className="compact-field"><RecordingOptionHelp label={t("record.preview.aspect")}>{t("record.preview.obsAspect")}</RecordingOptionHelp><Segmented ariaLabel={t("record.warmupResAspectLabel")}
      value={warmupOpts.aspect_ratio || ''} onChange={aspect_ratio => patchWarmup({ aspect_ratio })}
      options={[{ value: '', label: t("settings.presetAspectFollow") }, ...AR_OPTIONS.map(p => ({ value: p.ar, label: p.ar, title: `${p.sample} · ${t(p.tagKey)}` }))]} /></div>
    <div className="compact-line"><RecordingOptionHelp label={t('record.preview.resolution')}>{t('record.preview.obsResolution')}</RecordingOptionHelp><div className="compact-size">
      <TextInput ariaLabel={t("settings.presetResolutionWidth")} value={warmupOpts.resolution_width} placeholder={t('record.preview.width')} mono
        onChange={resolution_width => patchWarmup({ resolution_width })} />
      <span>×</span><TextInput ariaLabel={t("settings.presetResolutionHeight")} value={warmupOpts.resolution_height} placeholder={t('record.preview.height')} mono
        onChange={resolution_height => patchWarmup({ resolution_height })} /></div></div>
    {warmupResolutionError && <p className="compact-error" role="alert">{warmupResolutionError}</p>}
    <details className="output-fold">
      <summary><RecordingOptionHelp label={t('record.preview.obsTransition')}>{t('record.preview.obsHelp', { description: t("settings.presetTransitionDesc") })}</RecordingOptionHelp><small>{obsTransEnabled ? `${t({ Fade: 'record.warmupObsFade', Cut: 'record.warmupObsCut', Swipe: 'record.warmupObsSwipe' }[obsTransName])} · ${obsTransDurationMs} ms` : t('record.preview.off')}</small></summary>
      <div className="compact-line"><span>{t('record.preview.enableTransition')}</span><Switch ariaLabel={t("record.warmupObsEnable")} checked={obsTransEnabled} onChange={setObsTransEnabled} /></div>
      <Segmented ariaLabel={t("record.warmupSecObs")} value={obsTransName} disabled={!obsTransEnabled} onChange={setObsTransName}
        options={[{ value: 'Fade', label: t("record.warmupObsFade") }, { value: 'Cut', label: t("record.warmupObsCut") }, { value: 'Swipe', label: t("record.warmupObsSwipe") }]} />
      <div className="compact-line"><RecordingOptionHelp label={t('record.preview.duration')}>{t('record.preview.obsDuration')}</RecordingOptionHelp><NumberInput ariaLabel={t("settings.presetTransitionDuration")} min={0} max={2000} step={50}
        unit={t("settings.unitMs")} value={obsTransDurationMs} defaultValue={obsTransitionDefaultDuration} disabled={!obsTransEnabled} onChange={n => setObsTransDurationMs(Number(n))} /></div>
    </details>
  </section>;
}
