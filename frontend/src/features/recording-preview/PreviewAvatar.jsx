import React from 'react';
import { Cat, Compass, Diamond, Flame, Ghost, Moon, Mountain, Orbit, Rocket, Zap } from 'lucide-react';

// Original vector sample avatars, independent of captured matches and Steam profiles.
const STYLES = [
  [Orbit, '#18385c', '#68d9ed'], [Cat, '#69372b', '#ffb779'],
  [Moon, '#343058', '#b9a2ff'], [Mountain, '#17493e', '#86e6b3'],
  [Compass, '#214456', '#90d7ff'], [Rocket, '#66304d', '#ffa4d1'],
  [Zap, '#384b21', '#d0ef79'], [Ghost, '#3f3267', '#d4b1ff'],
  [Diamond, '#615222', '#ffe391'], [Flame, '#65332a', '#ff9781'],
];

export default function PreviewAvatar({ index = 0, size }) {
  const [Icon, background, accent] = STYLES[index % STYLES.length];
  return <svg viewBox="0 0 48 48" width={size || 48} height={size || 48} className="game-avatar" style={size ? { width: size, height: size, overflow: 'hidden' } : undefined} aria-hidden="true">
    <rect width="48" height="48" fill={background} />
    <path d="M0 0H48L0 48Z" fill={accent} opacity=".12" />
    <circle cx="43" cy="5" r="16" fill={accent} opacity=".15" />
    <Icon x="8" y="8" width="32" height="32" stroke={accent} strokeWidth="2" />
    <rect x="1" y="1" width="46" height="46" fill="none" stroke={accent} strokeOpacity=".45" />
  </svg>;
}
