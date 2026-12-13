import React, { useRef } from 'react';
import { Download, Upload } from 'lucide-react';
import { SettingsButton } from '../../pages/settings/SettingsControls.jsx';
import { RECORDING_PRESET_MAX_BYTES } from '../../utils/recordingPresetJson.js';
import { validateWarmupResolution } from '../../utils/warmupDefaults.js';
import { useT } from '../../i18n/useT.js';
import { exportPreviewPreset, importPreviewPreset } from './recordingPresetAdapter.js';

export default function PreviewPresetActions({ recording, updateRecording, onMessage }) {
  const input = useRef(null);
  const t = useT();
  const details = error => error.messageKey ? t(error.messageKey, error.messageParams)
    : error.field ? t('record.presetInvalidField', { field: error.field }) : error.message || String(error);

  async function importPreset(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (file.size > RECORDING_PRESET_MAX_BYTES) { onMessage(t('record.presetFileTooLarge')); return; }
    try {
      const value = JSON.parse(await file.text());
      // Validate before the React updater so failures leave the draft untouched.
      importPreviewPreset(value, recording);
      updateRecording(current => importPreviewPreset(value, current));
      onMessage(t('record.presetImported'));
    } catch (error) {
      onMessage(t('record.presetImportFailed', { error: details(error) }));
    }
  }

  function exportPreset() {
    const resolution = validateWarmupResolution(recording.warmup);
    if (!resolution.ok) { onMessage(t(resolution.messageKey, resolution.messageParams)); return; }
    try {
      const blob = new Blob([JSON.stringify(exportPreviewPreset(recording), null, 2)], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `cs2-insight-recording-preset-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 0);
      onMessage(t('record.presetExported'));
    } catch (error) {
      onMessage(t('record.presetExportFailed', { error: details(error) }));
    }
  }

  return <div className="preset-actions">
    <input ref={input} type="file" accept="application/json,.json" hidden aria-label={t('record.preview.presetFile')} onChange={importPreset} />
    <SettingsButton icon={Upload} onClick={() => input.current?.click()} title={t('record.presetShareDesc')}>{t('settings.presetImportBtn')}</SettingsButton>
    <SettingsButton icon={Download} onClick={exportPreset} title={t('record.presetShareDesc')}>{t('settings.presetExportBtn')}</SettingsButton>
  </div>;
}
