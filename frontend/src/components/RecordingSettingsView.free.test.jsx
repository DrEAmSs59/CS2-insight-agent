import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import API from '../api/api.js';
import RecordWarmupModal from './RecordWarmupModal.jsx';
import CommonParamsModal from './CommonParamsModal.jsx';
import { useLocaleStore } from '../i18n/localeStore.js';
import { useRecordingQueue } from '../stores/recordingQueueStore.js';
import { readRecordingSettingsView, useRecordingSettingsViewStore } from '../stores/recordingSettingsViewStore.js';
import { exportPreviewPreset, importPreviewPreset } from '../features/recording-preview/recordingPresetAdapter.js';
import { createRecordingDraft } from '../features/recording-preview/recordingDraft.js';

vi.mock('../api/api.js', () => ({ default: { get: vi.fn(), post: vi.fn() } }));
vi.mock('../features/recording-preview/cameraRenderer.js', () => ({
  createCameraRenderer: () => ({ update() {}, resize() {}, dispose() {} }),
}));
beforeEach(() => {
  localStorage.clear(); vi.clearAllMocks();
  useLocaleStore.getState().hydrate('zh');
  useRecordingSettingsViewStore.getState().setView('list');
  useRecordingQueue.setState({ presetPacing: {} });
  API.get.mockReturnValue(new Promise(() => {}));
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback) { this.callback = callback; }
    observe() { this.callback([{ contentRect: { width: 700 } }]); }
    disconnect() {}
  });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const click = (role, name) => fireEvent.click(screen.getByRole(role, { name, exact: true }));
async function visual() {
  click('radio', '可视化');
  await screen.findByRole('button', { name: '编辑布局' });
}

it('switches queue settings on the first click and remembers presentation across reopening', async () => {
  const props = { open: true, onClose: vi.fn(), onConfirm: vi.fn() };
  const ui = render(<RecordWarmupModal {...props} />);
  await visual();
  expect(readRecordingSettingsView()).toBe('visual');
  expect(screen.getByRole('tab', { name: '镜头与FOV' })).toBeTruthy();
  click('radio', '列表');
  expect(screen.getByRole('navigation', { name: '录制设置分组' })).toBeTruthy();
  await visual();
  ui.rerender(<RecordWarmupModal {...props} open={false} />);
  ui.rerender(<RecordWarmupModal {...props} />);
  expect(await screen.findByRole('button', { name: '编辑布局' })).toBeTruthy();
});

it('retains AnyHUD when its editor closes, saves it, restores it and submits it to OBS', async () => {
  const save = vi.fn().mockResolvedValue({ ok: true }), confirm = vi.fn();
  const props = { open: true, onClose: vi.fn(), onConfirm: confirm, onSaveSettings: save };
  const ui = render(<RecordWarmupModal {...props} />);
  await visual(); click('button', '编辑布局');
  fireEvent.change(screen.getByRole('spinbutton', { name: '组件 X 位置' }), { target: { value: '300' } });
  fireEvent.change(screen.getByRole('slider', { name: '组件大小' }), { target: { value: '1.25' } });
  click('button', '退出编辑'); click('button', '编辑布局');
  expect(screen.getByRole('spinbutton', { name: '组件 X 位置' }).value).toBe('300');
  await act(async () => click('button', '保存布局'));
  const warmup = save.mock.calls[0][0].default_record_warmup;
  expect(warmup.anyhud.enabled).toBe(true);
  expect(screen.getByText('布局已生效')).toBeTruthy();
  expect(warmup.anyhud.components.CS2InsightInputHud.placement.scale).toBe(1.25);
  expect(screen.queryByRole('button', { name: '保存布局' })).toBeNull();
  ui.unmount();
  render(<RecordWarmupModal {...props} defaultOverrides={warmup} />);
  await screen.findByRole('button', { name: '编辑布局' });
  expect(screen.getByText('布局已生效')).toBeTruthy();
  click('button', '编辑布局');
  expect(screen.getByRole('spinbutton', { name: '组件 X 位置' }).value).toBe('300');
  await act(async () => click('button', '开始录制'));
  expect(confirm.mock.calls[0][0].anyhud).toEqual(warmup.anyhud);
});

it('keeps Free controls and excludes Pro capabilities in every visual tab and AnyHUD', async () => {
  const confirm = vi.fn();
  render(<RecordWarmupModal open onClose={vi.fn()} onConfirm={confirm}
    experimentalPovEnabled captureSettings={{ capture_backend: 'hlae' }}
    defaultOverrides={{ death_effect_enabled: true, scoreboard_follow_enabled: true }} />);
  await visual();
  for (const name of ['画面与 HUD', 'POV HUD（实验性）', '场景效果（实验性）', '启动参数']) click('tab', name);
  click('button', '编辑布局');
  expect(screen.queryByRole('option', { name: '拓展数据' })).toBeNull();
  expect(document.querySelector('.game-stats')).toBeNull();
  expect(screen.queryByText(/HLAE|ReShade|POV 死亡效果|跟随玩家 TAB|拓展HUD|下雪|夜间暴雨/)).toBeNull();
  expect(API.get.mock.calls.some(([url]) => /native|capabilities|inspect3d|subtitle/.test(url))).toBe(false);
  click('button', '开始录制');
  expect(confirm).toHaveBeenCalledOnce();
  for (const key of ['capture_settings', 'recording_capture', 'recording_post_process', 'death_effect_enabled', 'scoreboard_follow_enabled']) {
    expect(confirm.mock.calls[0][0]).not.toHaveProperty(key);
  }
});

it('default settings save AnyHUD without losing pacing, and show failed saves in the editor', async () => {
  const save = vi.fn().mockResolvedValueOnce({ ok: false, error: 'test save failure' }).mockResolvedValue({ ok: true });
  useRecordingQueue.setState({ presetPacing: { pre_first_sec: 5, max_gap_sec: 150 } });
  render(<CommonParamsModal variant="page" open configReady onSaveAllCommonParams={save} />);
  await visual(); click('button', '编辑布局');
  fireEvent.change(screen.getByRole('slider', { name: '组件大小' }), { target: { value: '1.5' } });
  await act(async () => click('button', '保存布局'));
  expect(screen.getByRole('button', { name: '保存布局' })).toBeTruthy();
  await act(async () => click('button', '保存布局'));
  expect(save.mock.calls[1][0].default_record_warmup.anyhud.components.CS2InsightInputHud.placement.scale).toBe(1.5);
  expect(save.mock.calls[1][0].recording_global_pacing).toMatchObject({ pre_first_sec: 5, max_gap_sec: 150 });
  click('radio', '列表');
  expect(screen.getByRole('spinbutton', { name: '合并间隔' }).value).toBe('150');
});

it('round-trips layout and crosshair through Free preset import/export without Pro fields', () => {
  const draft = createRecordingDraft();
  draft.warmup.anyhud = { version: 2, enabled: true, components: { radar: { visible: false } }, crosshairPreset: 'cyan' };
  const file = exportPreviewPreset(draft);
  const result = importPreviewPreset(file, createRecordingDraft());
  expect(result.warmup.anyhud.crosshairPreset).toBe('cyan');
  expect(result.warmup.anyhud.components.radar.visible).toBe(false);
  expect(file.preset).not.toHaveProperty('capture_settings');
  expect(file.preset).not.toHaveProperty('recording_post_process');
});


it('saves cards, lines and emblem as one group', async () => {
  const save=vi.fn().mockResolvedValue({ok:true});
  render(<RecordWarmupModal open experimentalPovEnabled onClose={vi.fn()} onConfirm={vi.fn()} onSaveSettings={save}
    defaultOverrides={{anyhud:{version:2,enabled:true,coordinateSpace:'travel',defaultVisible:true,components:{'bottom-decoration':{visible:true},emblem:{visible:false,placement:{x:.5,y:.98,scale:1}}}}}} />);
  await visual();click('button','编辑布局');
  expect(screen.getByRole('option',{name:'底部卡牌、横条与阵营标识'})).toBeTruthy();
  for(const name of ['击杀卡牌','中央左横条','中央右横条','阵营／观战名片']) expect(screen.queryByRole('option',{name})).toBeNull();
  fireEvent.change(screen.getByRole('combobox',{name:'当前组件'}),{target:{value:'bottomDecoration'}});
  fireEvent.change(screen.getByRole('spinbutton',{name:'组件 X 位置'}),{target:{value:'200'}});
  click('button','隐藏此组件');
  await act(async()=>click('button','保存布局'));
  const layout=save.mock.calls[0][0].default_record_warmup.anyhud;
  expect(layout.components.emblem).toBeUndefined();
  expect(layout.components['bottom-decoration'].visible).toBe(false);
  expect(layout.components['bottom-decoration'].placement.x).toBeGreaterThan(0);
  expect(Object.keys(layout.components).sort()).toEqual(['bottom-decoration']);
});

it('keeps round kill cards after temporary kill notices expire', async () => {
  render(<RecordWarmupModal open experimentalPovEnabled onClose={vi.fn()} onConfirm={vi.fn()} defaultOverrides={{ persistent_killfeed: false }} />);
  await visual();
  vi.useFakeTimers();
  try {
    click('button', '击杀演示');
    await act(async () => vi.advanceTimersByTime(1400));
    await act(async () => vi.advanceTimersByTime(4200));
    expect(document.querySelector('.killfeed-lines')).toBeNull();
    const cards = document.querySelector('[data-hud="bottomDecoration"]');
    expect(cards.querySelectorAll('image[href*="/kill_1.svg"], image[href*="/kill_2.svg"], image[href*="/kill_3.svg"]')).toHaveLength(3);
  } finally { vi.useRealTimers(); }
});
