import CommonParamsModal from "../components/CommonParamsModal";
import { useAppShell } from "../context/AppShellContext";
export default function RecordingParamsPage({
  embedded = false,
  onRegisterSave,
  onRegisterDiscard,
  onSaveUiChange
}) {
  const s = useAppShell();
  return <CommonParamsModal variant={embedded ? "embedded" : "page"} open onClose={() => {}} configReady={s.savedRecordWarmupDefaults !== null} configRefreshKey={s.commonParamsRefreshKey} batchRecording={s.batchRecording} savedWarmupDefaults={s.savedRecordWarmupDefaults} onSaveAllCommonParams={s.saveAllCommonParams} experimentalPovEnabled={s.experimentalPovEnabled} recordingSkybox={s.recordingSkybox} recordingMapMaterial={s.recordingMapMaterial} recordingWeatherEffect={s.recordingWeatherEffect} recordingMapOverrides={s.recordingMapOverrides} cs2ExtraLaunchArgs={s.cs2ExtraLaunchArgs} recordInjectConsoleLines={s.recordInjectConsoleLines} obsTransitionEnabled={s.obsTransitionEnabled} obsTransitionName={s.obsTransitionName} obsTransitionDurationMs={s.obsTransitionDurationMs} onRegisterSave={onRegisterSave} onRegisterDiscard={onRegisterDiscard} onSaveUiChange={onSaveUiChange} />;
}
