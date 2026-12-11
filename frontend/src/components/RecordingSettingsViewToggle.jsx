import { Segmented } from '../pages/settings/SettingsControls.jsx';
import { useRecordingSettingsViewStore } from '../stores/recordingSettingsViewStore.js';
import { useT } from '../i18n/useT.js';

export default function RecordingSettingsViewToggle({ disabled = false }) {
  const { view, setView } = useRecordingSettingsViewStore();
  const t = useT();
  return <Segmented ariaLabel={t('record.settingsView')} value={view} onChange={setView} disabled={disabled}
    options={[{ value: 'list', label: t('record.settingsViewList') }, { value: 'visual', label: t('record.settingsViewVisual') }]} />;
}
