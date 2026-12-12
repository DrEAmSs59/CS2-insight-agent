import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { verifyRecordingPreviewAssets } from './recording-preview-assets.mjs';

const { files } = JSON.parse(readFileSync(new URL('./recording-preview-assets.json', import.meta.url), 'utf8'));

test('the checked-out preview assets satisfy the release manifest', () => {
  assert.equal(verifyRecordingPreviewAssets(), Object.keys(files).length);
});

test('missing and same-size modified preview assets are reported by name', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'recording-preview-test-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const [name] = Object.keys(files);
  const original = readFileSync(new URL('../public/recording-preview/' + name, import.meta.url));
  const path = join(dir, name);
  mkdirSync(dirname(path), { recursive: true });
  assert.throws(() => verifyRecordingPreviewAssets(dir), e => e.message.includes(name + ': missing'));
  original[0] ^= 1;
  writeFileSync(path, original);
  assert.throws(() => verifyRecordingPreviewAssets(dir), e => e.message.includes(name + ': checksum mismatch'));
});
