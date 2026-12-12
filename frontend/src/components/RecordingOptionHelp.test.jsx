import React from 'react';
import fs from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import RecordingOptionHelp from './RecordingOptionHelp.jsx';
import { useLocaleStore } from '../i18n/localeStore.js';

let styles;
beforeEach(() => {
  useLocaleStore.setState({ effectiveLocale: 'zh' });
  // Vitest transforms CSS imports; inject the actual stylesheet to exercise
  // selector matching against the body portal, not just its React contents.
  styles = document.createElement('style');
  styles.textContent = fs.readFileSync('src/components/RecordingOptionHelp.css', 'utf8');
  document.head.append(styles);
});
afterEach(() => { cleanup(); styles.remove(); vi.restoreAllMocks(); });

describe('recording explanation portals', () => {
  it.each(['settings', 'queue'])('displays fixed help above the %s entry without scrolling the page', entry => {
    const focus = vi.spyOn(HTMLElement.prototype, 'focus');
    const { container } = render(<div style={entry === 'queue' ? { position: 'fixed', zIndex: 100 } : {}}>
      <div className="recording-preview-app"><RecordingOptionHelp label="视野 FOV">调整视野范围</RecordingOptionHelp></div>
    </div>);
    const trigger = screen.getByRole('button', { name: '视野 FOV说明' });
    fireEvent.click(trigger);
    const dialog = screen.getByRole('dialog', { name: '视野 FOV说明' });
    expect(dialog.parentElement).toBe(document.body);
    expect(container.contains(dialog)).toBe(false);
    expect(getComputedStyle(dialog).position).toBe('fixed');
    expect(Number(getComputedStyle(dialog).zIndex)).toBeGreaterThan(100);
    expect(document.activeElement).toBe(dialog);
    expect(focus).toHaveBeenLastCalledWith({ preventScroll: true });
    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: '视野 FOV说明' })).toBeNull();
    expect(document.activeElement).toBe(trigger);
    expect(focus).toHaveBeenLastCalledWith({ preventScroll: true });
  });

  it('tracks a scrolling anchor, keeps clicks inside open, and dismisses outside', () => {
    render(<RecordingOptionHelp label="准星预设">预设说明</RecordingOptionHelp>);
    const trigger = screen.getByRole('button', { name: '准星预设说明' });
    const rect = vi.spyOn(trigger, 'getBoundingClientRect').mockReturnValue({ bottom: 100 });
    fireEvent.click(trigger);
    const dialog = screen.getByRole('dialog', { name: '准星预设说明' });
    expect(dialog.style.top).toBe('108px');
    rect.mockReturnValue({ bottom: 180 });
    fireEvent.scroll(window);
    expect(dialog.style.top).toBe('188px');
    fireEvent.pointerDown(dialog);
    expect(screen.getByRole('dialog')).toBe(dialog);
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole('button', { name: '关闭说明' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
