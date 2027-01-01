import React from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import RecordingSettingsPreview from './RecordingSettingsPreview.jsx';
import { STORAGE_KEY } from './previewModel.js';
import { MapFxProvider } from '../../components/MapFxStatus.jsx';
import API from '../../api/api.js';
import { useLocaleStore } from '../../i18n/localeStore.js';
vi.mock('./cameraRenderer.js', () => ({ createCameraRenderer: () => ({ update() {}, resize() {}, dispose() {} }) }));
vi.mock('../../api/api.js', () => ({ default: { get: vi.fn(() => new Promise(() => {})), post: vi.fn() } }));
beforeEach(() => {
  localStorage.clear();
  useLocaleStore.setState({ effectiveLocale: 'zh' });
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback) { this.callback = callback; }
    observe() { this.callback([{ contentRect: { width: 840 } }]); }
    disconnect() {}
  });
  vi.stubGlobal('PointerEvent', MouseEvent);
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const click = (role, name) => fireEvent.click(screen.getByRole(role, { name, exact: true }));

describe('recording preview interactions', () => {
  it('selects and hides POV radio separately from chat and remembers it after saving', async () => {
    const view = render(<RecordingSettingsPreview />);
    click('button', '编辑布局');
    const radio = () => view.container.querySelector('[data-hud="radio"]');
    const chat = () => view.container.querySelector('[data-hud="chat"]');
    expect(chat()).toBeNull();
    expect(radio().textContent).toContain('闪光弹');
    fireEvent.pointerDown(radio(), { button: 0 });
    expect(screen.getByRole('combobox', { name: '当前组件' }).value).toBe('radio');
    expect(screen.queryByRole('slider', { name: '组件大小' })).toBeNull();
    expect(screen.queryByRole('spinbutton', { name: '组件 X 位置' })).toBeNull();
    click('button', '隐藏此组件');
    expect(radio()).toBeNull();
    click('switch', '屏蔽文字聊天');
    expect(chat().textContent).toContain('[ALL]');
    expect(radio()).toBeNull();
    await act(async () => click('button', '保存布局'));
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY)).recording.warmup.anyhud;
    expect(saved.components.radio).toEqual({ visible: false });
    expect(saved.components.chat).toBeUndefined();
    view.unmount();
    const reopened = render(<RecordingSettingsPreview />);
    expect(reopened.container.querySelector('[data-hud="radio"]')).toBeNull();
    click('button', '编辑布局');
    const select = screen.getByRole('combobox', { name: '当前组件' });
    fireEvent.change(select, { target: { value: 'radio' } });
    click('button', '显示此组件');
    expect(reopened.container.querySelector('[data-hud="radio"]')).toBeTruthy();
    fireEvent.change(select, { target: { value: 'chat' } });
    click('button', '隐藏此组件');
    expect(reopened.container.querySelector('[data-hud="chat"]')).toBeNull();
    expect(reopened.container.querySelector('[data-hud="radio"]')).toBeTruthy();
  });
  it('omits the radio item and sample outside POV HUD', () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 2, recording: { povEnabled: false }, layout: {} }));
    const { container } = render(<RecordingSettingsPreview />);
    click('button', '编辑布局');
    expect(container.querySelector('option[value="radio"]')).toBeNull();
    expect(container.querySelector('[data-hud="radio"]')).toBeNull();
  });
  it('round trips source pixels after scaling a 4:3 layout and keeps the bottom edge in view', async () => {
    const recording = { warmup: { input_hud_enabled: true, aspect_ratio: '4:3', resolution_width: '1440', resolution_height: '1080' } };
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 2, recording, layout: {} }));
    const view = render(<RecordingSettingsPreview />);
    click('button', '编辑布局');
    const pos = axis => screen.getByRole('spinbutton', { name: '组件 '+axis+' 位置' });
    fireEvent.change(pos('X'), { target: { value: '538' } });
    fireEvent.change(pos('Y'), { target: { value: '1080' } });
    expect(pos('Y').value).toBe('890');
    fireEvent.change(screen.getByRole('slider', { name: '组件大小' }), { target: { value: '1.5' } });
    expect(pos('X').value).toBe('538');
    expect(pos('Y').value).toBe('795');
    await act(async () => click('button', '保存布局'));
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY)).recording.warmup.anyhud;
    expect(saved.components.CS2InsightInputHud.placement.x).toBeCloseTo(538 / 1440);
    expect(saved.components.CS2InsightInputHud.placement.y).toBe(1);
    view.unmount();
    render(<RecordingSettingsPreview />);
    click('button', '编辑布局');
    expect(pos('X').value).toBe('538');
    expect(pos('Y').value).toBe('795');
  });

  it('shows the projected size and highlights a conflict only while the other panel is visible', () => {
    const { container } = render(<RecordingSettingsPreview />);
    click('button', '编辑布局');
    expect(container.querySelector('.hud-measurements').textContent).toContain('367 × 190 px');
    for (const axis of ['X', 'Y']) {
      fireEvent.change(screen.getByRole('spinbutton', { name: '组件 '+axis+' 位置' }), { target: { value: '0' } });
    }
    expect(container.querySelector('.overlap-warning').textContent).toMatch(/雷达.*重叠/);
    expect(container.querySelector('.hud-intersection')).toBeTruthy();
    expect(screen.getByRole('button', { name: '保存布局' }).disabled).toBe(false);
    fireEvent.change(screen.getByRole('combobox', { name: '当前组件' }), { target: { value: 'radar' } });
    click('button', '隐藏此组件');
    expect(container.querySelector('.hud-intersection')).toBeNull();
    expect(container.querySelector('.overlap-warning')).toBeNull();
    click('button', '退出编辑');
    expect(container.querySelector('.hud-measurements')).toBeNull();
  });


  it('shows an active layout after hiding the keyboard and clears it on reset', async () => {
    const view = render(<RecordingSettingsPreview />);
    expect(screen.queryByText('布局已生效')).toBeNull();
    expect(screen.queryByRole('switch', { name: /AnyHUD/ })).toBeNull();
    click('button', '编辑布局');
    click('button', '隐藏此组件');
    await act(async () => click('button', '保存布局'));
    expect(screen.getByText('布局已生效')).toBeTruthy();
    expect(document.querySelector('[data-hud="input"]')).toBeNull();
    view.unmount();
    render(<RecordingSettingsPreview />);
    expect(screen.getByText('布局已生效')).toBeTruthy();
    click('button', '编辑布局');
    click('button', '恢复全部默认布局');
    await act(async () => click('button', '保存布局'));
    expect(screen.queryByText('布局已生效')).toBeNull();
    expect(document.querySelector('[data-hud="input"]')).toBeTruthy();
  });

  it('previews the selected map, restores global editing and keeps saved overrides', async () => {
    API.get.mockResolvedValue({ data: { status: 'ready', scene_layers: true, sand_supported: true } });
    const view = render(<MapFxProvider><RecordingSettingsPreview /></MapFxProvider>);
    click('tab', '场景效果（实验性）');
    await screen.findByText('MapFX 工坊资源包已安装');
    const haze = () => document.querySelector('.camera-sand')?.style.backgroundImage;
    click('button', 'Nuke');
    click('button', '扬沙');
    const nuke = haze();
    expect(nuke).toBeTruthy();
    click('button', '全局设置');
    expect(haze()).toBeUndefined();
    click('button', '扬沙');
    expect(haze()).not.toBe(nuke);
    click('button', 'Cache');
    expect(haze()).toBe(nuke);
    click('button', 'Ancient');
    expect(haze()).not.toBe(nuke);
    click('button', '全局设置');
    click('button', '原版');
    click('button', '保存设置');
    view.unmount();
    render(<MapFxProvider><RecordingSettingsPreview /></MapFxProvider>);
    click('tab', '场景效果（实验性）');
    await screen.findByText('MapFX 工坊资源包已安装');
    expect(haze()).toBeUndefined();
    click('button', 'Cache');
    expect(haze()).toBeUndefined();
    click('button', 'Nuke');
    expect(haze()).toBe(nuke);
    click('button', '跟随全局设置');
    expect(haze()).toBeUndefined();
    API.get.mockImplementation(() => new Promise(() => {}));
  });
  it.each([true, false])('localizes OBS and AnyHUD without resetting the layout (POV %s)', async povEnabled => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 2, recording: { povEnabled }, layout: {} }));
    const assertEnglish = () => {
      const labels = [...document.querySelectorAll('[aria-label], [placeholder], [title], [alt]')]
        .flatMap(el => ['aria-label', 'placeholder', 'title', 'alt'].map(attr => el.getAttribute(attr)));
      const text = [document.body.textContent, ...labels].join(' ');
      expect(text.match(/.{0,16}(?:\p{Script=Han}|record\.preview\.).{0,26}/gu)).toBeNull();
    };
    render(<RecordingSettingsPreview />);
    act(() => useLocaleStore.setState({ effectiveLocale: 'en' }));
    expect(screen.getByText('OBS transition')).toBeTruthy();
    click('button', 'Help for Aspect ratio');
    expect(screen.getByRole('dialog', { name: 'Help for Aspect ratio' })).toBeTruthy();
    assertEnglish();
    click('button', 'Close help');
    expect(screen.queryByText(/HLAE/)).toBeNull();
    for (const tab of screen.getAllByRole('tab')) {
      fireEvent.click(tab);
      assertEnglish();
    }
    expect(screen.getByRole('button', { name: 'TAB scoreboard' }).disabled).toBe(povEnabled);
    if (!povEnabled) {
      click('button', 'TAB scoreboard');
      expect(screen.getByText('Competitive | Dust II')).toBeTruthy();
      assertEnglish();
      click('button', 'TAB scoreboard');
    }
    click('button', 'Edit layout');
    const input = screen.getByRole('button', { name: 'Edit Keyboard and mouse' });
    fireEvent.focus(input);
    const x = screen.getByRole('spinbutton', { name: 'Element X position' });
    const start = Number(x.value);
    fireEvent.keyDown(input, { key: 'ArrowRight' });
    expect(Number(x.value)).toBe(start + 2);
    fireEvent.keyDown(input, { key: 'ArrowRight', shiftKey: true });
    expect(Number(x.value)).toBe(start + 12);
    expect(document.querySelector('.layout-tip, .prototype-note')).toBeNull();
    assertEnglish();
    act(() => useLocaleStore.setState({ effectiveLocale: 'zh' }));
    expect(screen.getByText('布局编辑')).toBeTruthy();
    expect(screen.getByRole('combobox', { name: '当前组件' }).value).toBe('input');
    expect(Number(screen.getByRole('spinbutton', { name: '组件 X 位置' }).value)).toBe(start + 12);
    expect(document.body.textContent).not.toMatch(/选中后也可用方向键微调|保存布局会一并/);
    act(() => useLocaleStore.setState({ effectiveLocale: 'en' }));
    await act(async () => click('button', 'Save layout'));
    expect(screen.getByText('Layout saved in this browser.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Edit layout' }).getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByText('Layout active')).toBeTruthy();
    assertEnglish();
  });
});
