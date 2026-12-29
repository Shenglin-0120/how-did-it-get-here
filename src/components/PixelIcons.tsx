import React from 'react';
import type { AdvancementFrame } from '../data/advancements';
import { asset } from '../lib/asset';

interface PixelIconProps {
  icon: string;
  size?: number;
  className?: string;
}

/**
 * Renders authentic vanilla Minecraft 3D Invicon sprites fetched from Minecraft Wiki / vanilla client.
 */
export const PixelIcon: React.FC<PixelIconProps> = ({ icon, size = 32, className = '' }) => {
  return (
    <img
      src={asset(`/mc-icons/${icon}.png`)}
      alt={icon.replace(/_/g, ' ')}
      width={size}
      height={size}
      loading="lazy"
      decoding="async"
      draggable={false}
      className={`pixel-crisp shrink-0 object-contain select-none ${className}`}
      style={{ width: size, height: size }}
    />
  );
};

export type BadgeVisualState = 'locked' | 'unlocked' | 'flagshipOnly' | 'shared' | 'preview';

interface AdvancementBadgeProps {
  icon: string;
  frame: AdvancementFrame;
  state?: BadgeVisualState;
  size?: number;
  selected?: boolean;
}

/**
 * Authentic Minecraft advancement badge using official vanilla Task / Goal / Challenge frame PNGs
 * paired with authentic in-game item/block sprites.
 */
export const AdvancementBadge: React.FC<AdvancementBadgeProps> = ({
  icon,
  frame,
  state = 'unlocked',
  size = 50,
  selected = false,
}) => {
  const obtained = state !== 'locked';
  const frameSrc = asset(`/mc-icons/frames/${frame}_frame_${obtained ? 'obtained' : 'unobtained'}.png`);
  const iconPx = Math.round(size * 0.62);

  const frameFilter = (() => {
    if (selected) {
      return 'drop-shadow(0 0 10px rgba(250, 204, 21, 0.9))';
    }
    if (state === 'flagshipOnly') {
      return 'hue-rotate(235deg) saturate(1.55) brightness(1.1) drop-shadow(0 0 12px rgba(168, 85, 247, 0.65))';
    }
    if (state === 'shared') {
      return 'hue-rotate(95deg) saturate(1.3) brightness(1.05) drop-shadow(0 0 10px rgba(52, 211, 153, 0.5))';
    }
    if (!obtained) {
      return 'brightness(0.72) contrast(1.08)';
    }
    if (frame === 'challenge') {
      return 'drop-shadow(0 0 12px rgba(232, 121, 249, 0.45))';
    }
    if (frame === 'goal') {
      return 'drop-shadow(0 0 10px rgba(250, 204, 21, 0.35))';
    }
    return 'drop-shadow(0 0 8px rgba(251, 191, 36, 0.28))';
  })();

  const showGlint = obtained && frame === 'challenge';

  return (
    <div
      className={`relative inline-flex shrink-0 items-center justify-center select-none transition-transform duration-150 ${
        selected ? 'scale-110' : ''
      }`}
      style={{ width: size, height: size }}
    >
      <img
        src={frameSrc}
        alt={`${frame} frame`}
        width={size}
        height={size}
        draggable={false}
        className="pixel-crisp pointer-events-none absolute inset-0 h-full w-full"
        style={{ filter: frameFilter }}
      />

      <div
        className={`relative z-10 flex items-center justify-center ${
          !obtained ? 'opacity-50 grayscale-[0.45]' : ''
        }`}
      >
        <PixelIcon icon={icon} size={iconPx} />
      </div>

      {/* Subtle authentic enchantment glint sweep on unlocked Challenge badges */}
      {showGlint && (
        <span
          aria-hidden="true"
          className="challenge-glint pointer-events-none absolute inset-[4px] z-10 overflow-hidden rounded-sm"
        />
      )}
    </div>
  );
};
