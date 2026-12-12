import React from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import RecordingSettingsPreview from './RecordingSettingsPreview.jsx';
import { STORAGE_KEY } from './previewModel.js';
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
    click('switch', 'Edit AnyHUD');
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
    expect(screen.getByRole('switch', { name: 'Edit AnyHUD' }).checked).toBe(false);
    assertEnglish();
  });
});
