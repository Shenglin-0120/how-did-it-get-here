import React, { useMemo, useState } from 'react';
import { AdvancementBadge } from './PixelIcons';
import type { AdvancementFrame } from '../data/advancements';
import { asset } from '../lib/asset';

interface AiItem {
  id: string;
  name: string;
  src: string;
  glow: string;
}

interface McItem {
  id: string;
  icon: string;
  frame: AdvancementFrame;
  labelEn: string;
  labelZh: string;
}

const AI_VENDORS: AiItem[] = [
  { id: 'openai', name: 'OpenAI', src: '/ai-logos/openai.svg', glow: 'rgba(248,250,252,0.35)' },
  { id: 'claude', name: 'Claude', src: '/ai-logos/claude.svg', glow: 'rgba(217,119,87,0.5)' },
  { id: 'gemini', name: 'Gemini', src: '/ai-logos/gemini.svg', glow: 'rgba(96,165,250,0.55)' },
  { id: 'deepseek', name: 'DeepSeek', src: '/ai-logos/deepseek.svg', glow: 'rgba(79,110,247,0.55)' },
  { id: 'qwen', name: 'Qwen', src: '/ai-logos/qwen.svg', glow: 'rgba(139,92,246,0.55)' },
  { id: 'grok', name: 'Grok', src: '/ai-logos/grok.svg', glow: 'rgba(226,232,240,0.4)' },
  { id: 'meta', name: 'Meta', src: '/ai-logos/meta.svg', glow: 'rgba(56,189,248,0.5)' },
  { id: 'kimi', name: 'Kimi', src: '/ai-logos/kimi.svg', glow: 'rgba(23,131,255,0.5)' },
  { id: 'mistral', name: 'Mistral', src: '/ai-logos/mistral.svg', glow: 'rgba(250,204,21,0.5)' },
];

const MC_ADVANCEMENTS: McItem[] = [
  { id: 'bucket', icon: 'bucket', frame: 'challenge', labelEn: 'How Did We Get Here?', labelZh: '为什么会变成这样呢？' },
  { id: 'dragon', icon: 'dragon_head', frame: 'task', labelEn: 'Free the End', labelZh: '解放末地' },
  { id: 'fire_charge', icon: 'fire_charge', frame: 'challenge', labelEn: 'Return to Sender', labelZh: '见鬼去吧' },
  { id: 'elytra', icon: 'elytra', frame: 'goal', labelEn: "Sky's the Limit", labelZh: '天空即为极限' },
  { id: 'mace', icon: 'mace', frame: 'challenge', labelEn: 'Over-Overkill', labelZh: '天降正义' },
  { id: 'spear', icon: 'spear', frame: 'goal', labelEn: 'Mob Kabob', labelZh: '生物串串香' },
  { id: 'diamond', icon: 'diamond', frame: 'task', labelEn: 'Diamonds!', labelZh: '钻石！' },
  { id: 'beacon', icon: 'beacon', frame: 'goal', labelEn: 'Beaconator', labelZh: '信标工程师' },
  { id: 'ender_eye', icon: 'ender_eye', frame: 'task', labelEn: 'Eye Spy', labelZh: '隔墙有眼' },
  { id: 'totem', icon: 'totem_of_undying', frame: 'goal', labelEn: 'Postmortal', labelZh: '超越生死' },
];

const SPARK_COLORS_AI = ['#c084fc', '#60a5fa', '#f472b6', '#38bdf8', '#fb923c', '#f8fafc'];
const SPARK_COLORS_MC = ['#facc15', '#34d399', '#e879f9', '#38bdf8', '#fb923c', '#a855f7'];

// Deterministic pseudo-random helper per burst seed so every hover feels alive & balanced
function seeded(seed: number, idx: number): number {
  const x = Math.sin(seed * 9301 + idx * 49297 + 233) * 10000;
  return x - Math.floor(x);
}

interface BurstWordProps {
  variant: 'ai' | 'mc';
  children: React.ReactNode;
  className?: string;
  compact?: boolean;
}

export const BurstWord: React.FC<BurstWordProps> = ({
  variant,
  children,
  className = '',
  compact = false,
}) => {
  const [active, setActive] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [burstKey, setBurstKey] = useState(0);

  const isOpen = active || pinned;

  const triggerBurst = () => {
    setBurstKey((k) => k + 1);
    setActive(true);
  };

  const handleTogglePin = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (pinned) {
      setPinned(false);
      setActive(false);
    } else {
      setBurstKey((k) => k + 1);
      setPinned(true);
      setActive(true);
    }
  };

  const count = variant === 'ai' ? AI_VENDORS.length : MC_ADVANCEMENTS.length;

  // Well-spaced elliptical explosion vectors around the word so badges never collide
  const vectors = useMemo(() => {
    const rxBase = compact ? 175 : 225;
    const ryBase = compact ? 92 : 118;
    const angleOffset = (seeded(burstKey, 99) - 0.5) * 0.42;
    return Array.from({ length: count }, (_, i) => {
      const baseAngle = (i / count) * Math.PI * 2 - Math.PI / 2 + angleOffset;
      const jitterAngle = (seeded(burstKey, i * 3 + 1) - 0.5) * 0.16;
      const a = baseAngle + jitterAngle;
      const rScale = 0.88 + seeded(burstKey, i * 3 + 2) * 0.28;
      // Push horizontal spread slightly wider than vertical so top/bottom stays inside viewport
      const tx = Math.cos(a) * rxBase * rScale;
      const ty = Math.sin(a) * ryBase * rScale;
      const rot = (seeded(burstKey, i * 3 + 3) - 0.5) * 20;
      const delayMs = i * 20;
      return { tx, ty, rot, delayMs };
    });
  }, [burstKey, count, compact]);

  // 16 explosive micro-sparks / pixel confetti particles
  const sparks = useMemo(() => {
    const palette = variant === 'ai' ? SPARK_COLORS_AI : SPARK_COLORS_MC;
    return Array.from({ length: 16 }, (_, i) => {
      const a = (i / 16) * Math.PI * 2 + seeded(burstKey, i + 40) * 0.35;
      const dist = (compact ? 115 : 155) + seeded(burstKey, i + 60) * 95;
      return {
        sx: `${Math.cos(a) * dist}px`,
        sy: `${Math.sin(a) * dist * 0.68}px`,
        sr: `${Math.round((seeded(burstKey, i + 80) - 0.5) * 320)}deg`,
        size: variant === 'mc' ? 6 + Math.round(seeded(burstKey, i + 100) * 5) : 5 + Math.round(seeded(burstKey, i + 100) * 4),
        color: palette[i % palette.length],
        delayMs: Math.round(seeded(burstKey, i + 120) * 90),
      };
    });
  }, [burstKey, variant, compact]);

  return (
    <span
      className={`relative inline-block align-baseline ${isOpen ? 'z-50' : 'z-10'}`}
      onMouseEnter={triggerBurst}
      onMouseLeave={() => setActive(false)}
      onClick={handleTogglePin}
    >
      {/* Interactive trigger word */}
      <span
        role="button"
        tabIndex={0}
        onFocus={triggerBurst}
        onBlur={() => setActive(false)}
        className={`relative z-30 inline-block cursor-pointer select-none rounded-[3px] px-1.5 transition-transform duration-200 ${
          isOpen ? 'scale-105' : 'hover:scale-105'
        }`}
        style={{
          filter: isOpen
            ? variant === 'ai'
              ? 'drop-shadow(0 0 16px rgba(255,255,85,0.75))'
              : 'drop-shadow(0 0 16px rgba(255,255,85,0.75))'
            : undefined,
        }}
      >
        <span className={className}>{children}</span>
        {/* Minecraft-style flat pixel underline (yellow = interactive, like vanilla advancement text) */}
        <span
          className={`pointer-events-none absolute inset-x-1 -bottom-0.5 h-[4px] transition-all duration-200 ${
            isOpen
              ? 'bg-[#ffff55] opacity-100 shadow-[0_2px_0_#3f3f15]'
              : 'bg-[#ffff55]/80 opacity-80 shadow-[0_2px_0_rgba(63,63,21,0.8)]'
          }`}
        />
      </span>

      {/* Explosive Radial Overlay Layer */}
      <span
        aria-hidden={!isOpen}
        className="pointer-events-none absolute left-1/2 top-1/2 z-40 h-0 w-0"
      >
        {/* Shockwave rings (re-mounted per burstKey so animation replays cleanly) */}
        {isOpen && (
          <React.Fragment key={`fx-${burstKey}`}>
            <span
              className={`animate-shockwave absolute left-0 top-0 h-20 w-20 rounded-full border-2 ${
                variant === 'ai'
                  ? 'border-purple-400/70 shadow-[0_0_30px_rgba(168,85,247,0.5)]'
                  : 'border-amber-300/80 shadow-[0_0_30px_rgba(250,204,21,0.5)]'
              }`}
            />
            <span
              className={`animate-shockwave absolute left-0 top-0 h-14 w-14 rounded-full border ${
                variant === 'ai' ? 'border-sky-300/60' : 'border-emerald-300/70'
              }`}
              style={{ animationDelay: '90ms' }}
            />

            {/* Explosive micro-sparks / MC pixel confetti */}
            {sparks.map((sp, i) => (
              <span
                key={`sp-${i}`}
                className={`animate-spark absolute left-0 top-0 ${
                  variant === 'mc' ? 'rounded-[1px]' : 'rounded-full'
                }`}
                style={
                  {
                    width: sp.size,
                    height: sp.size,
                    backgroundColor: sp.color,
                    boxShadow: `0 0 10px ${sp.color}`,
                    animationDelay: `${sp.delayMs}ms`,
                    '--sx': sp.sx,
                    '--sy': sp.sy,
                    '--sr': sp.sr,
                  } as React.CSSProperties
                }
              />
            ))}
          </React.Fragment>
        )}

        {/* Exploding Badges */}
        {variant === 'ai'
          ? AI_VENDORS.map((vendor, i) => {
              const v = vectors[i];
              return (
                <span
                  key={vendor.id}
                  className="absolute left-0 top-0 will-change-transform"
                  style={{
                    transform: isOpen
                      ? `translate(-50%, -50%) translate(${v.tx}px, ${v.ty}px) scale(1)`
                      : 'translate(-50%, -50%) translate(0px, 0px) scale(0.15)',
                    opacity: isOpen ? 1 : 0,
                    transition: isOpen
                      ? `transform 520ms cubic-bezier(0.16, 1.28, 0.3, 1) ${v.delayMs}ms, opacity 220ms ease-out ${v.delayMs}ms`
                      : 'transform 260ms cubic-bezier(0.4, 0, 1, 1), opacity 180ms ease-in',
                  }}
                >
                  <span
                    className={`flex items-center gap-2 rounded-[4px] border border-white/25 bg-[#0f1221]/95 px-3 py-2 backdrop-blur-md ${
                      isOpen ? 'animate-burst-bob' : ''
                    }`}
                    style={
                      {
                        boxShadow: `0 10px 30px rgba(0,0,0,0.6), 0 0 22px ${vendor.glow}`,
                        animationDelay: `${(i % 4) * 280}ms`,
                        '--rot': `${v.rot.toFixed(1)}deg`,
                      } as React.CSSProperties
                    }
                  >
                    <img
                      src={asset(vendor.src)}
                      alt={vendor.name}
                      width={24}
                      height={24}
                      className="h-6 w-6 shrink-0 object-contain"
                    />
                    <span className="font-mono-tech whitespace-nowrap text-xs font-bold tracking-normal text-white">
                      {vendor.name}
                    </span>
                  </span>
                </span>
              );
            })
          : MC_ADVANCEMENTS.map((adv, i) => {
              const v = vectors[i];
              return (
                <span
                  key={adv.id}
                  className="absolute left-0 top-0 will-change-transform"
                  style={{
                    transform: isOpen
                      ? `translate(-50%, -50%) translate(${v.tx}px, ${v.ty}px) scale(1)`
                      : 'translate(-50%, -50%) translate(0px, 0px) scale(0.15)',
                    opacity: isOpen ? 1 : 0,
                    transition: isOpen
                      ? `transform 540ms cubic-bezier(0.16, 1.28, 0.3, 1) ${v.delayMs}ms, opacity 220ms ease-out ${v.delayMs}ms`
                      : 'transform 260ms cubic-bezier(0.4, 0, 1, 1), opacity 180ms ease-in',
                  }}
                >
                  <span
                    className={`flex flex-col items-center ${isOpen ? 'animate-burst-bob' : ''}`}
                    style={
                      {
                        animationDelay: `${(i % 5) * 240}ms`,
                        '--rot': `${v.rot.toFixed(1)}deg`,
                      } as React.CSSProperties
                    }
                  >
                    <AdvancementBadge
                      icon={adv.icon}
                      frame={adv.frame}
                      state={adv.id === 'bucket' ? 'flagshipOnly' : 'unlocked'}
                      size={52}
                    />
                  </span>
                </span>
              );
            })}
      </span>
    </span>
  );
};
