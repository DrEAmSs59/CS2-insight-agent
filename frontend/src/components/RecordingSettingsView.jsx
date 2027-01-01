import { lazy, Suspense, useState } from 'react';
import RecordingSettingsSections from './RecordingSettingsSections.jsx';
import RecordingOutputSettings from './RecordingOutputSettings.jsx';
import { SettingsHelpContext } from '../pages/settings/SettingsControls.jsx';
import { useRecordingSettingsViewStore } from '../stores/recordingSettingsViewStore.js';
import { createRecordingDraft } from '../features/recording-preview/recordingDraft.js';
import { useT } from '../i18n/useT.js';

const VisualSettings = lazy(() => import('../features/recording-preview/RecordingSettingsPreview.jsx'));

// Both presentations receive the parent's live state and original callbacks.
// No preview draft is imported, and save/cancel/record stay with the parent.
export default function RecordingSettingsView({ aliasEditor, onSaveAnyHud, anyHudSaveDisabled = false, ...props }) {
  const view = useRecordingSettingsViewStore(s => s.view);
  const t = useT();
  const [editingMap, setEditingMap] = useState("");
  if (view === 'list') return <RecordingSettingsSections {...props} editingMap={editingMap} setEditingMap={setEditingMap} />;
  const recording = {
    ...createRecordingDraft(), warmup: props.warmupOpts,
    povEnabled: props.povEnabled, skyboxId: props.skyboxId,
    mapMaterialId: props.mapMaterialId, weatherEffectId: props.weatherEffectId,
    mapOverrides: props.mapOverrides, editingMap,
    transition: { enabled: props.obsTransEnabled, name: props.obsTransName, durationMs: props.obsTransDurationMs },
    launchArgs: props.localCs2ExtraLaunchArgs, consoleLines: props.localRecordInjectLines,
    aliases: aliasEditor || { enabled: false, drafts: {} },
  };
  return <fieldset disabled={props.batchRecording || props.saveDisabled} className="min-w-0 border-0 p-0">
    <Suspense fallback={<p role="status" className="p-4 text-sm text-cs2-text-muted">{t('record.settingsViewLoading')}</p>}>
      <SettingsHelpContext.Provider value={true}>
        <VisualSettings recording={recording} onAnyHudChange={anyhud => props.patchWarmup({ anyhud })}
          onSaveAnyHud={onSaveAnyHud} anyHudSaveDisabled={anyHudSaveDisabled}
          outputControls={<RecordingOutputSettings {...props} compact id="preview-canvas" />}
          controls={<RecordingSettingsSections {...props} editingMap={editingMap} setEditingMap={setEditingMap}
            idPrefix="preview" cameraSliders separateSceneEffects compactPovRows includeOutput={false} />}
        />
      </SettingsHelpContext.Provider>
    </Suspense>
  </fieldset>;
}
