import { createHash } from 'node:crypto';
import { readFileSync, existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontend = fileURLToPath(new URL('../', import.meta.url));
export function verifyRecordingPreviewAssets(root = resolve(frontend, 'public/recording-preview')) {
  const manifest = JSON.parse(readFileSync(new URL('./recording-preview-assets.json', import.meta.url), 'utf8'));
  const files = Object.entries(manifest.files);
  if (!files.length) throw new Error('Recording preview manifest is empty.');
  const errors = [];
  for (const [name, expected] of files) {
    const path = resolve(root, name);
    if (!existsSync(path)) { errors.push(`${name}: missing`); continue; }
    const bytes = readFileSync(path);
    if (bytes.length !== expected.bytes || createHash('sha256').update(bytes).digest('hex') !== expected.sha256) {
      errors.push(`${name}: checksum mismatch`);
    }
  }
  if (errors.length) throw new Error(`Recording preview verification failed in ${root}. Check that the assets and recording-preview-assets.json come from the same commit.\n${errors.join('\n')}`);
  return files.length;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const count = verifyRecordingPreviewAssets(process.argv[2]);
  console.log(`Verified ${count} recording preview files (size and SHA-256).`);
}

export function recordingPreviewAssets() {
  return { name: 'recording-preview-assets', apply: 'build', buildStart() { verifyRecordingPreviewAssets(); } };
}
