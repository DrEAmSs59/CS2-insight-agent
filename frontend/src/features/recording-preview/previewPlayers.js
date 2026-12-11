// Explicit sample identities: never submitted to a recording or Demo endpoint.
export const PREVIEW_PLAYER_NAMES = Array.from({ length: 10 }, (_, index) => `Player${index + 1}`);
export const PREVIEW_ALIAS_DEMOS = [{ key: 'preview', label: '综合预览 · 示例玩家' }];
export const PREVIEW_ALIAS_ROSTERS = {
  preview: PREVIEW_PLAYER_NAMES.map((name, index) => ({ steamid64: `preview-player-${index}`, name, team_number: index < 5 ? 3 : 2 })),
};
