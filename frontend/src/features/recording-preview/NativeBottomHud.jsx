import React, { useId } from 'react';
import { useT } from '../../i18n/useT.js';

const ASSETS = '/recording-preview/native-hud/';

// CS2 hudhealthammocenter: coordinates are native 1080p panel units.
// The outer preview/AnyHUD projection alone handles output scaling/stretching.
function GreenAssets({ id, additive = false }) {
  return <filter id={id} colorInterpolationFilters="sRGB">
    <feColorMatrix type="matrix" values={`0.502 0 0 0 0  0 1 0 0 0  0 0 0 0 0  ${additive ? '0.2126 0.7152 0.0722 0 0' : '0 0 0 1 0'}`} />
  </filter>;
}

export function NativeHealth() {
  const t = useT();
  const tint = useId();
  return <svg className="native-bottom-hud" viewBox="0 0 116 72" aria-label={t('record.preview.hp')}>
    <defs><GreenAssets id={tint} /></defs>
    <image href={`${ASSETS}armor_helmet.svg`} x="0" y="19" width="46" height="44" filter={`url(#${tint})`} />
    <text className="native-hud-number" x="23" y="46" fontSize="18" textAnchor="middle">96</text>
    <text className="native-hud-number" x="81" y="47" fontSize="42" textAnchor="middle">77</text>
    <rect x="49" y="54" width="65" height="8" fill="#a52c27" stroke="#000" strokeWidth="1" />
    <rect x="50" y="55" width="48.5" height="6" fill="currentColor" />
  </svg>;
}

export function NativeAmmo() {
  const t = useT();
  const tint = useId();
  return <svg className="native-bottom-hud" viewBox="0 0 132 72" aria-label={t('record.preview.ammo')}>
    <defs><GreenAssets id={tint} /></defs>
    <text className="native-hud-number" x="35" y="47" fontSize="42" textAnchor="middle">20</text>
    <text className="native-hud-number" x="99" y="44" fontSize="32" textAnchor="end">3</text>
    <image href={`${ASSETS}ammo_reserve_magazine.svg`} x="104" y="20" width="28" height="32" filter={`url(#${tint})`} />
    <rect x="2.5" y="54" width="65" height="4" fill="currentColor" stroke="#000" strokeWidth="1" />
  </svg>;
}

// Settled card transforms from HUD--NumKills--1…5; retain the native SVG's
// transparent canvas and rotate around its panel, not around the visible card.
const CARDS = [[], [[0, 0, 0]], [[-2, 2, -6], [2, 0, 6]],
  [[-3, 4, -12], [0, 2, 0], [3, 0, 12]],
  [[-5, 6, -18], [-2, 4, -6], [2, 2, 6], [5, 0, 18]],
  [[-7, 8, -24], [-3, 6, -12], [0, 4, 0], [3, 2, 12], [7, 0, 24]]];

export function NativeBottomDecoration({ kills }) {
  const t = useT();
  const id = useId();
  const cards = CARDS[Math.max(0, Math.min(5, Math.trunc(kills) || 0))];
  const imageWidth = 152 * 48 / 126;
  const imageX = (150 - imageWidth) / 2;
  return <svg className="pov-bottom-decoration" viewBox="0 0 432 204" aria-label={t('record.preview.element.bottomDecoration')}>
    <defs>
      <GreenAssets id={`${id}-tint`} additive />
      <linearGradient id={`${id}-line`} gradientUnits="userSpaceOnUse" x1="0" y1="152" x2="184" y2="152">
        <stop stopColor="#197e32" stopOpacity=".15" /><stop offset=".3" stopColor="#259e38" stopOpacity=".8" /><stop offset="1" stopColor="#68d944" />
      </linearGradient>
      <mask id={`${id}-card`} maskUnits="userSpaceOnUse" x={imageX} y="74" width={imageWidth} height="152">
        <image href={`${ASSETS}kill_mask.svg`} x={imageX} y="74" width={imageWidth} height="152" />
      </mask>
    </defs>
    {/* Preview readability only: thicker lines and larger, tinted cards at small display sizes. */}
    <path d="M0 152H184" stroke={`url(#${id}-line)`} strokeWidth="2.5" />
    <path d="M0 152H184" transform="translate(432 0) scale(-1 1)" stroke={`url(#${id}-line)`} strokeWidth="2.5" />
    <g transform="translate(216 130) scale(1.3) translate(-75 -130)">
      {cards.map(([x, y, angle], i) => <g key={i} transform={`translate(${x} ${y}) rotate(${angle} 75 150)`}>
        <rect x={imageX} y="74" width={imageWidth} height="152" fill="#176c2c" fillOpacity=".65" mask={`url(#${id}-card)`} />
        <image href={`${ASSETS}kill_${i + 1}.svg`} x={imageX} y="74" width={imageWidth} height="152" filter={`url(#${id}-tint)`} />
        <image href={`${ASSETS}kill_pip_${i % 2 === 0 ? 'headshot' : 'default'}.svg`} x={imageX} y="74" width={imageWidth} height="152" filter={`url(#${id}-tint)`} />
      </g>)}
    </g>
    <svg x="184" y="120" width="64" height="64" viewBox="808 969 64 64" aria-label={t('record.preview.ctLogo')}>
      <defs><clipPath id={`${id}-emblem`}><circle cx="840" cy="1001" r="31" /></clipPath></defs>
      <image href="/recording-preview/portraits.jpg" width="1680" height="1050" clipPath={`url(#${id}-emblem)`} />
    </svg>
  </svg>;
}
