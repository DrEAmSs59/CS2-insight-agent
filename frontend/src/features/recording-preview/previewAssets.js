// Only the bundled preview pack is read here; no extraction or replay runtime.
export async function readAsset(path, signal, baseUrl) {
  const response = await fetch(baseUrl + path, { signal });
  if (!response.ok) throw new Error(`预览资源 ${path}: HTTP ${response.status}`);
  if (path.endsWith('.gz')) {
    const blob = await response.blob();
    const header = new Uint8Array(await blob.slice(0, 2).arrayBuffer());
    // Vite may decompress gzip itself; desktop asset handlers can return raw bytes.
    if (header[0] === 0x1f && header[1] === 0x8b) {
      return new Response(blob.stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
    }
    return blob.arrayBuffer();
  }
  return path.endsWith('.json') ? response.json() : response.blob();
}

export function assetLifetime() {
  const resources = new Set();
  let closed = false;
  const release = value => value.close ? value.close() : value.dispose();
  return {
    own(value) {
      if (closed) release(value);
      else resources.add(value);
      return value;
    },
    dispose() {
      closed = true;
      resources.forEach(release);
      resources.clear();
    },
  };
}
