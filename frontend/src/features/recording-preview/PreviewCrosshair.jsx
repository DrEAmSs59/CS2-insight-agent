import React from 'react';

// 8 px bars, 2 px thickness, 4 px gap at the 1080p reference height.
// Render in the game stage so output stretching also applies to the reticle.
export default function PreviewCrosshair({ color, className, size = 26 }) {
  return <svg className={className} width={size} height={size} viewBox="-13 -13 26 26" aria-hidden="true" focusable="false">
    <path fill={color} stroke="#000000" strokeWidth="1" paintOrder="stroke" d="M-1-12h2v8h-2z M-1 4h2v8h-2z M-12-1h8v2h-8z M4-1h8v2h-8z" />
  </svg>;
}
