import { createHash } from 'node:crypto';
import { readFileSync, existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontend = fileURLToPath(new URL('../', import.meta.url));
export function verifyRecordingPreviewAssets(root = resolve(frontend, 'public/recording-preview')) {
  const manifest = JSON.parse(readFileSync(new URL('./recording-preview-assets.json', import.meta.url), 'utf8'));
  const errors = [];
  for (const [name, expected] of Object.entries(manifest.files)) {
    const path = resolve(root, name);
    if (!existsSync(path)) { errors.push(`${name}: missing`); continue; }
    const bytes = readFileSync(path);
    if (bytes.length !== expected.bytes || createHash('sha256').update(bytes).digest('hex') !== expected.sha256) {
      errors.push(`${name}: checksum mismatch`);
    }
  }
  if (errors.length) throw new Error(`Recording preview resources are incomplete. Restore the verified resource archive into frontend/public/recording-preview before building.\n${errors.join('\n')}`);
  return Object.keys(manifest.files).length;
}

export function recordingPreviewAssets() {
  return { name: 'recording-preview-assets', apply: 'build', buildStart() { verifyRecordingPreviewAssets(); } };
}
