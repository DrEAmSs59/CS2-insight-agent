import React from 'react';
import { SettingsHelpContext } from '../../pages/settings/SettingsControls.jsx';
import RecordingSettingsSections from '../../components/RecordingSettingsSections.jsx';
import PlayerAliasesSection from '../../components/PlayerAliasesSection.jsx';
import { PLAYER_ALIAS_ENTRY_VISIBLE } from '../../utils/playerAliases.js';
import { validateWarmupResolution } from '../../utils/warmupDefaults.js';
import { useT } from '../../i18n/useT.js';
import { PREVIEW_ALIAS_ROSTERS } from './previewPlayers.js';
import { RECORD_WARMUP_DEFAULT_OBS_TRANSITION } from '../../components/recordingQueue/recordingWarmupDefaults.js';

// Reuse the original controls, resource inspection and explicit recovery action.
// Settings callbacks edit only the local preview draft.
export default function ExistingRecordingControls({ recording, update, editingMap, setEditingMap }) {
  const t = useT();
  const resolution = validateWarmupResolution(recording.warmup);
  const set = key => value => update(prev => ({ ...prev, [key]: typeof value === 'function' ? value(prev[key]) : value }));
  const patchTransition = patch => update(prev => ({ ...prev, transition: { ...prev.transition, ...patch } }));
  return <SettingsHelpContext.Provider value={true}>
    <RecordingSettingsSections idPrefix="preview" visible separateSceneEffects compactPovRows includeOutput={false}
      cameraPreview={{ viewmodelFov: recording.cameraPreview.viewmodelFov,
        onViewmodelFovChange: viewmodelFov => update(prev => ({ ...prev,
          cameraPreview: { ...prev.cameraPreview, viewmodelFov },
        })) }}
      warmupResolutionError={resolution.ok ? '' : t(resolution.messageKey, resolution.messageParams)}
      warmupOpts={recording.warmup} patchWarmup={patch => update(prev => ({ ...prev, warmup: { ...prev.warmup, ...patch } }))}
      povEnabled={recording.povEnabled} setPovEnabled={set('povEnabled')}
      skyboxId={recording.skyboxId} setSkyboxId={set('skyboxId')}
      mapMaterialId={recording.mapMaterialId} setMapMaterialId={set('mapMaterialId')}
      weatherEffectId={recording.weatherEffectId} setWeatherEffectId={set('weatherEffectId')}
      mapOverrides={recording.mapOverrides} setMapOverrides={set('mapOverrides')}
      editingMap={editingMap} setEditingMap={setEditingMap}
      obsTransEnabled={recording.transition.enabled} setObsTransEnabled={enabled => patchTransition({enabled})}
      obsTransName={recording.transition.name} setObsTransName={name => patchTransition({name})}
      obsTransDurationMs={recording.transition.durationMs} setObsTransDurationMs={durationMs => patchTransition({durationMs})}
      obsTransitionDefaultDuration={RECORD_WARMUP_DEFAULT_OBS_TRANSITION.durationMs}
      localCs2ExtraLaunchArgs={recording.launchArgs} setLocalCs2ExtraLaunchArgs={set('launchArgs')}
      localRecordInjectLines={recording.consoleLines} setLocalRecordInjectLines={set('consoleLines')}
      experimentalContent={PLAYER_ALIAS_ENTRY_VISIBLE ? <PlayerAliasesSection
        demos={[{ key: 'preview', label: t('record.preview.players') }]} providedRosters={PREVIEW_ALIAS_ROSTERS}
        value={recording.aliases} onChange={set('aliases')} layout="rows"
        description={t('record.preview.aliases')}
      /> : null}
    />
  </SettingsHelpContext.Provider>;
}
