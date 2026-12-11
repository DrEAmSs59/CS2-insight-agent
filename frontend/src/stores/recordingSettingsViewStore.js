import { create } from 'zustand';

export const RECORDING_SETTINGS_VIEW_KEY = 'cs2-insight.recording-settings-view.v1';
export function readRecordingSettingsView() {
  try { return localStorage.getItem(RECORDING_SETTINGS_VIEW_KEY) === 'visual' ? 'visual' : 'list'; }
  catch { return 'list'; }
}

// Presentation preference only; recording parameters keep their existing owners.
export const useRecordingSettingsViewStore = create(set => ({
  view: readRecordingSettingsView(),
  setView(view) {
    if (view !== 'list' && view !== 'visual') return;
    try { localStorage.setItem(RECORDING_SETTINGS_VIEW_KEY, view); } catch { /* Keep usable in this session. */ }
    set({ view });
  },
}));
