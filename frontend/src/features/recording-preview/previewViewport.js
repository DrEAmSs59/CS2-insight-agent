export const REFERENCE_WIDTH = 1680;
export const REFERENCE_HEIGHT = 945;
const BASE_ASPECT = 16 / 9;
const ASPECTS = { '4:3': 4 / 3, '16:9': BASE_ASPECT, '16:10': 16 / 10 };

export function previewViewport(recording) {
  const output = recording.warmup;
  const selected = output.aspect_ratio;
  const width = Number(output.resolution_width);
  const height = Number(output.resolution_height);
  const resolutionAspect = Number.isFinite(width) && Number.isFinite(height) && width > 0 && height > 0 ? width / height : BASE_ASPECT;
  const sourceAspect = ASPECTS[selected] || resolutionAspect;
  // OBS preview follows the owner's default stretched capture composition.
  // This does not configure or read the user's OBS scene transform.
  const displayAspect = BASE_ASPECT;
  return { sourceAspect, displayAspect, width: REFERENCE_HEIGHT * sourceAspect, height: REFERENCE_HEIGHT,
    hostWidthPercent: Math.min(1, displayAspect / BASE_ASPECT) * 100 };
}

// Keep existing 1680×1050 drafts: map available movement space, preserving
// centered and edge-relative positions without stretching individual HUD panels.
export function projectHudPlacement(item, placement, viewport) {
  const scale = Math.min(placement.scale, viewport.width / item.w, viewport.height / item.h);
  const xRatio = Math.max(0, viewport.width - item.w * scale) / (REFERENCE_WIDTH - item.w * placement.scale);
  const yRatio = Math.max(0, viewport.height - item.h * scale) / (1050 - item.h * placement.scale);
  return { x: placement.x * xRatio, y: placement.y * yRatio, scale, xRatio, yRatio };
}

export function previewDragDelta(dx, dy, scaleX, scaleY, placement) {
  return { x: placement.xRatio > 0 ? dx / (scaleX * placement.xRatio) : 0,
    y: placement.yRatio > 0 ? dy / (scaleY * placement.yRatio) : 0 };
}
