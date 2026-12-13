// Saved analyses identify standalone defuses by the parser's defuse-kit weapon.
export function isStandaloneDefuse(clip) {
  return clip?.category === "highlight" && clip.kill_count === 0 && !clip.kill_ticks?.length
    && (clip.weapon_used === "拆弹器" || clip.weapon_used === "defuse_kit");
}
