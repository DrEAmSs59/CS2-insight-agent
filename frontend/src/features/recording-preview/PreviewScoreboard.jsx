import React, { useId } from 'react';
import { useT } from '../../i18n/useT.js';
import { Signal, Skull, Trophy } from 'lucide-react';
import Avatar from './PreviewAvatar.jsx';

// Geometry measured from hud-tab-bots.jpg: (480, 278), 960 × 584 at 1920 × 1080.
// Keep the ten editable sample identities; no tournament branding or captured names.
const COLUMNS = [592, 639, 689, 739, 798, 854];
const HEADINGS = [
  'record.preview.score.money',
  'record.preview.score.kills',
  'record.preview.score.deaths',
  'record.preview.score.assists',
  'record.preview.score.headshots',
  'record.preview.score.damage',
];
const COLORS = ['#b6d8ed', '#dfca7b'];
const ROWS = [
  ['$2750', 2, 1, 0, 50, 381], ['$50', 2, 2, 1, 0, 111],
  ['$0', 3, 3, 0, 66, 186], ['$600', 0, 1, 1, 33, 335],
  ['$50', 2, 2, 0, 100, 100], ['$2150', 2, 1, 0, 50, 381],
  ['$3350', 2, 2, 1, 0, 111], ['$4850', 3, 3, 0, 66, 186],
  ['$3250', 0, 1, 1, 33, 335], ['$3250', 2, 2, 0, 100, 100],
];

export default function PreviewScoreboard({ names }) {
  const t = useT();
  const texture = useId();
  const playerClip = useId();
  return <svg className="game-scoreboard" viewBox="0 0 960 584" aria-label={t('record.preview.scoreSample')}>
    <defs>
      <pattern id={texture} width="3" height="3" patternUnits="userSpaceOnUse">
        <path d="M0 0H3M0 0V3" stroke="#b5b5a3" strokeWidth=".6" opacity=".08" />
      </pattern>
      <clipPath id={playerClip}><rect x="231" y="0" width="317" height="26" /></clipPath>
    </defs>
    <path d="M4 0H956L960 4V580L956 584H4L0 580V4Z" fill="#252623" opacity=".88" />
    <path d="M4 0H956L960 4V580L956 584H4L0 580V4Z" fill={`url(#${texture})`} />
    <g transform="translate(26 25)">
      <rect width="23" height="23" fill="#b79438" />
      <path d="M12 0H23V23H5Z" fill="#2f4764" />
      <path d="M14 5L11 9L8 16M11 10L16 12L19 9M11 11L14 18" fill="none" stroke="#ddd" strokeWidth="3" />
    </g>
    <text x="60" y="45" className="scoreboard-heading">{t('record.preview.competitive')}</text>
    <text x="880" y="40" textAnchor="end" className="scoreboard-time">5:46</text>
    <path d="M20 57H880" stroke="#a1a398" strokeOpacity=".2" />
    <Signal x="140" y="98" width="20" height="22" color="#d0d1c8" />
    {HEADINGS.map((label, column) => <text key={label} x={COLUMNS[column]} y="119" textAnchor="middle" className="scoreboard-heading-cell">{t(label)}</text>)}

    {[0, 1].map(team => <g key={team} fill={COLORS[team]}>
      <circle cx="60" cy={team ? 404 : 162} r="39" fill={COLORS[team]} opacity={team ? '.14' : '.07'} />
      <circle cx="60" cy={team ? 404 : 162} r="38" fill="none" stroke={COLORS[team]} strokeOpacity=".13" strokeWidth="2" />
      <text x="60" y={team ? 427 : 185} textAnchor="middle" className="scoreboard-score">{team ? 2 : 0}</text>
      <text x="60" y={team ? 461 : 220} textAnchor="middle" className="scoreboard-team-label">{team ? 'T' : 'CT'}</text>
      <text x="60" y={team ? 490 : 249} textAnchor="middle" className="scoreboard-alive">{t('record.preview.teamAlive')}</text>
      {names.slice(team * 5, team * 5 + 5).map((name, row) => {
        const index = team * 5 + row;
        return <g key={index} transform={`translate(0 ${team ? 364 + row * 26 : 122 + row * 26})`}>
          <rect x="110" width="770" height="24" fill={index === 0 ? '#91bed8' : '#d4d4ca'} opacity={index === 0 ? '.21' : row % 2 ? '.1' : '.17'} />
          <text x="151" y="19" textAnchor="middle" className="scoreboard-ping">{[12, 8, 23, 10, 16][row]}</text>
          <g transform="translate(202 0)"><Avatar index={index} size={24} /></g>
          <g clipPath={`url(#${playerClip})`}><text x="232" y="19" className="scoreboard-player-name">{name}</text></g>
          {ROWS[index].map((value, column) => <text key={column} x={COLUMNS[column]} y="19" textAnchor="middle" className="scoreboard-value">{value}</text>)}
        </g>;
      })}
    </g>)}

    <g className="scoreboard-halves" textAnchor="middle">
      <text x="40" y="276" fill={COLORS[0]}>0</text><text x="80" y="276" fill={COLORS[0]}>0</text>
      <text x="40" y="302">{t('record.preview.first')}</text><text x="80" y="302">{t('record.preview.second')}</text>
      <text x="40" y="326">{t('record.preview.half')}</text><text x="80" y="326">{t('record.preview.half')}</text>
      <text x="40" y="355" fill={COLORS[1]}>2</text><text x="80" y="355" fill={COLORS[1]}>0</text>
    </g>
    <g className="scoreboard-round-history">
      {Array.from({ length: 24 }, (_, round) => <path key={round} d={`M${180 + round * 20} 307h17`} stroke={round < 2 ? COLORS[1] : '#b4b6ac'} strokeOpacity={round < 2 ? '.9' : round < 12 ? '.4' : '.12'} />)}
      <Skull x="181" y="312" width="16" height="16" color={COLORS[1]} />
      <Skull x="201" y="312" width="16" height="16" color={COLORS[1]} />
      <path d="M430 282V332" stroke="#909289" strokeOpacity=".3" />
      <Trophy x="442" y="286" width="17" height="17" color="#a1a49a" />
      {[5, 10, 15, 20].map((round, index) => <text key={round} x={270 + index * 105} y="312" opacity={index > 1 ? '.2' : '.6'}>{round}</text>)}
    </g>
    <g className="scoreboard-loss">
      {[0, 1].map(team => <g key={team}>{[0, 1, 2, 3].map(n => <path key={n} d={`M${816 + n * 15} ${team ? 328 : 290}h12`} stroke={n === 0 ? COLORS[team] : '#111'} strokeWidth="2" />)}</g>)}
      <text x="816" y="315">{t('record.preview.lossBonus')}</text>
    </g>
    <text x="930" y="565" textAnchor="end" className="scoreboard-footer">{t('record.preview.cursor')}</text>
  </svg>;
}
