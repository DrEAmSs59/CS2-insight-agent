const radians = degrees => degrees * Math.PI / 180;
const finite = (value, fallback) => Number.isFinite(Number(value)) && value !== '' ? Number(value) : fallback;
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

// Source camera settings express horizontal FOV at 4:3; WebGL takes vertical FOV.
export function verticalFov(horizontal) {
  return 2 * Math.atan(.75 * Math.tan(radians(horizontal / 2))) * 180 / Math.PI;
}

export function cameraProjection(recording) {
  const warmup = recording.warmup;
  const fov = warmup.apply_fov ? clamp(finite(warmup.fov_cs_debug, 90), 60, 120) : 90;
  // OFF preserves personal game settings in recording. The preview baseline is 68
  // and does not claim to read the user's live profile.
  const viewmodel = warmup.viewmodel_fov_68 ? clamp(finite(recording.cameraPreview?.viewmodelFov, 68), 60, 68) : 68;
  // Ordinary fov_cs_debug also changes the viewmodel projection.
  const projectedViewmodel = clamp(viewmodel + (fov - 90), 1, 179);
  return { fov, viewmodel, projectedViewmodel, verticalViewmodel: verticalFov(projectedViewmodel),
    thirdPerson: !!warmup.third_person_camera,
    // A fixed-position pinhole view is exactly a central crop of its widest view.
    // Continuous projection, not a frame lookup. HUD is outside this transform.
    worldScale: Math.tan(radians(120 / 2)) / Math.tan(radians(fov / 2)),
  };
}
