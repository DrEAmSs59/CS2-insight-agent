import React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, expect, it } from 'vitest';
import { BUILTIN_RECORDING_SKYBOX_IDS, recordingSkyboxPreviewUrl } from '../../utils/recordingSkybox.js';
import SkyboxPreviewButton from './SkyboxPreviewButton.jsx';

// jsdom has no native modal top layer.
const prototype = HTMLDialogElement.prototype;
beforeAll(() => {
  prototype.showModal = function () { this.open = true; };
  prototype.close = function () { this.open = false; };
});
afterAll(() => {
  delete prototype.showModal;
  delete prototype.close;
});
afterEach(cleanup);

function openPreview(skyboxId, resources) {
  render(<div className="recording-preview-app">
    <SkyboxPreviewButton skyboxId={skyboxId} resources={resources} />
  </div>);
  const trigger = screen.getByRole('button');
  fireEvent.click(trigger);
  const dialog = screen.getByRole('dialog');
  expect(dialog.closest('.recording-preview-app')).toBeTruthy();
  return { trigger, dialog, image: screen.getByRole('img') };
}

it.each(BUILTIN_RECORDING_SKYBOX_IDS)('uses a dedicated CS2 photo only inside the %s dialog', id => {
  const { image } = openPreview(id, [{ id, preview_url: '/library.webp' }]);
  expect(image.getAttribute('src')).toBe('/recording-preview/skyboxes/' + id + '.jpg');
  expect(recordingSkyboxPreviewUrl(id)).toBe('/skyboxes/' + id + '.webp');
});

it('retains imported panoramas and restores focus when closed', () => {
  const id = 'custom:' + 'a'.repeat(32);
  const { trigger, dialog, image } = openPreview(id, [{ id, preview_url: '/custom.webp' }]);
  expect(image.getAttribute('src')).toBe('/custom.webp');
  fireEvent.click(image);
  expect(dialog.open).toBe(true);
  fireEvent.click(dialog);
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).toBe(trigger);
});

it('allows retry after a missing screenshot', () => {
  const { image, trigger, dialog } = openPreview('cartoon5');
  fireEvent.error(image);
  expect(screen.getByRole('status')).toBeTruthy();
  fireEvent.click(dialog.querySelector('button'));
  fireEvent.click(trigger);
  expect(screen.getByRole('img')).toBeTruthy();
});
