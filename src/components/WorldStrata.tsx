import React, { useEffect, useRef, useState } from 'react';
import { asset, assetUrl } from '../lib/asset';

export interface WorldStratum {
  id: string;
  sectionId: string;
  yTarget: number;
  biomeId: string;
  nameEn: string;
  nameZh: string;
}

export const WORLD_STRATA: WorldStratum[] = [
  { id: 'sky', sectionId: 'hero', yTarget: 256, biomeId: 'minecraft:sky_limit', nameEn: 'Cloud Layer', nameZh: '天空云层' },
  { id: 'mountains', sectionId: 'mechanism', yTarget: 148, biomeId: 'minecraft:jagged_peaks', nameEn: 'Jagged Peaks', nameZh: '雪山之巅' },
  { id: 'plains', sectionId: 'showcase', yTarget: 64, biomeId: 'minecraft:plains', nameEn: 'Plains Surface', nameZh: '地表平原' },
  { id: 'lush', sectionId: 'tree', yTarget: 18, biomeId: 'minecraft:lush_caves', nameEn: 'Lush Caves', nameZh: '繁茂矿洞' },
  { id: 'deep_dark', sectionId: 'rules', yTarget: -34, biomeId: 'minecraft:deep_dark', nameEn: 'Deep Dark', nameZh: '深暗之域' },
  { id: 'deepslate', sectionId: 'leaderboard', yTarget: -56, biomeId: 'minecraft:deepslate_depths', nameEn: 'Deepslate', nameZh: '深板岩层' },
  { id: 'bedrock', sectionId: 'resources', yTarget: -64, biomeId: 'minecraft:bedrock', nameEn: 'Bedrock', nameZh: '基岩层' },
];

export interface WorldDepthState {
  y: number;
  stratum: WorldStratum;
  progress: number; // 0..1
}

/**
 * Continuously interpolates Minecraft Y altitude (256 -> -64) and active Biome from live scroll position.
 */
export function useWorldDepth(atBuildLimit: boolean): WorldDepthState {
  const [depth, setDepth] = useState<WorldDepthState>({
    y: 256,
    stratum: WORLD_STRATA[0],
    progress: 0,
  });

  useEffect(() => {
    const compute = () => {
      const sy = window.scrollY;
      const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      const progress = Math.max(0, Math.min(1, sy / maxScroll));

      // Gather true document-relative Y anchor positions of each section (immune to nested position:relative parents!)
      const anchors: Array<{ top: number; stratum: WorldStratum }> = [];
      for (const s of WORLD_STRATA) {
        if (s.sectionId === 'hero') {
          anchors.push({ top: 0, stratum: s });
        } else {
          const el = document.getElementById(s.sectionId);
          if (el) {
            const docTop = el.getBoundingClientRect().top + sy;
            const targetTop =
              s.id === 'bedrock'
                ? Math.min(Math.max(1, maxScroll - 32), Math.max(1, docTop - 180))
                : Math.max(1, docTop - 180);
            anchors.push({ top: targetTop, stratum: s });
          }
        }
      }
      // Ensure final anchor reaches bedrock at document bottom
      if (anchors.length >= 2) {
        if (progress >= 0.96) {
          setDepth({
            y: -64,
            stratum: WORLD_STRATA[WORLD_STRATA.length - 1],
            progress,
          });
          return;
        }
        let activeIdx = 0;
        for (let i = 0; i < anchors.length; i++) {
          if (sy >= anchors[i].top - 60) {
            activeIdx = i;
          }
        }
        const cur = anchors[activeIdx];
        const next = anchors[Math.min(anchors.length - 1, activeIdx + 1)];
        let yVal = cur.stratum.yTarget;
        if (next && next.top > cur.top) {
          const frac = Math.max(0, Math.min(1, (sy - cur.top) / (next.top - cur.top)));
          yVal = cur.stratum.yTarget + (next.stratum.yTarget - cur.stratum.yTarget) * frac;
        } else if (progress > 0.94) {
          yVal = -64;
        }
        setDepth({
          y: Math.round(yVal),
          stratum: cur.stratum,
          progress,
        });
      }
    };

    compute();
    window.addEventListener('scroll', compute, { passive: true });
    window.addEventListener('resize', compute, { passive: true });
    return () => {
      window.removeEventListener('scroll', compute);
      window.removeEventListener('resize', compute);
    };
  }, []);

  if (atBuildLimit) {
    return {
      y: 320,
      stratum: {
        id: 'limit',
        sectionId: 'hero',
        yTarget: 320,
        biomeId: 'minecraft:build_limit',
        nameEn: 'Build Limit',
        nameZh: '建筑上限',
      },
      progress: 0,
    };
  }

  return depth;
}

/**
 * Overscroll hook for the Y=320 Build Limit Easter Egg:
 * When scrollY <= 2 and user scrolls UP (wheel deltaY < 0) or pulls down on touch,
 * smoothly slides the entire page downward to uncover the hidden Build Limit layer behind it!
 */
export function useBuildLimitOverscroll() {
  const [pullPx, setPullPx] = useState(0);
  const pullRef = useRef(0);
  const decayTimerRef = useRef<number | null>(null);
  const touchStartYRef = useRef<number | null>(null);

  const MAX_PULL = 124;

  const scheduleSnapBack = (ms = 500) => {
    if (decayTimerRef.current !== null) {
      window.clearTimeout(decayTimerRef.current);
    }
    decayTimerRef.current = window.setTimeout(() => {
      pullRef.current = 0;
      setPullPx(0);
    }, ms);
  };

  const peekLimit = () => {
    window.scrollTo({ top: 0, behavior: 'smooth' });
    pullRef.current = MAX_PULL;
    setPullPx(MAX_PULL);
    scheduleSnapBack(1400);
  };

  useEffect(() => {
    const onWheel = (e: WheelEvent) => {
      if (window.scrollY <= 2 && e.deltaY < 0) {
        // User is scrolling upward at the very top of the world (Y=319)!
        const add = Math.min(42, Math.abs(e.deltaY) * 0.62);
        const next = Math.min(MAX_PULL, pullRef.current + add);
        pullRef.current = next;
        setPullPx(next);
        scheduleSnapBack(500);
      } else if (pullRef.current > 0 && e.deltaY > 0) {
        pullRef.current = 0;
        setPullPx(0);
      }
    };

    const onTouchStart = (e: TouchEvent) => {
      if (window.scrollY <= 2 && e.touches.length === 1) {
        touchStartYRef.current = e.touches[0].clientY;
      } else {
        touchStartYRef.current = null;
      }
    };

    const onTouchMove = (e: TouchEvent) => {
      if (touchStartYRef.current !== null && window.scrollY <= 2) {
        const dy = e.touches[0].clientY - touchStartYRef.current;
        if (dy > 6) {
          const next = Math.min(MAX_PULL, dy * 0.68);
          pullRef.current = next;
          setPullPx(next);
        }
      }
    };

    const onTouchEnd = () => {
      touchStartYRef.current = null;
      if (pullRef.current > 0) {
        scheduleSnapBack(500);
      }
    };

    const onScroll = () => {
      if (window.scrollY > 8 && pullRef.current > 0) {
        pullRef.current = 0;
        setPullPx(0);
      }
    };

    window.addEventListener('wheel', onWheel, { passive: true });
    window.addEventListener('touchstart', onTouchStart, { passive: true });
    window.addEventListener('touchmove', onTouchMove, { passive: true });
    window.addEventListener('touchend', onTouchEnd, { passive: true });
    window.addEventListener('scroll', onScroll, { passive: true });

    return () => {
      window.removeEventListener('wheel', onWheel);
      window.removeEventListener('touchstart', onTouchStart);
      window.removeEventListener('touchmove', onTouchMove);
      window.removeEventListener('touchend', onTouchEnd);
      window.removeEventListener('scroll', onScroll);
      if (decayTimerRef.current !== null) window.clearTimeout(decayTimerRef.current);
    };
  }, []);

  return { pullPx, peekLimit, isRevealed: pullPx > 10 };
}

/**
 * Side-view pixel-art Steve looking straight down holding a Dirt block on the LEFT,
 * with the top edge of the placed Dirt pillar pixel-locked to the Y=319 dashed ceiling line,
 * and the build-limit message centered cleanly right alongside the dashed line.
 */
export const BuildLimitUnderlay: React.FC<{
  lang: 'en' | 'zh';
  pullPx: number;
}> = ({ lang, pullPx }) => {
  const ratio = Math.min(1, pullPx / 96);
  const LINE_Y = 66; // Shared exact pixel anchor for dashed line, Steve's boots, and top Dirt block edge!

  return (
    <div
      aria-hidden={pullPx < 4}
      className="pointer-events-none fixed inset-x-0 top-0 z-0 h-[124px] overflow-hidden"
      style={{
        opacity: ratio > 0.02 ? 1 : 0,
        background: 'linear-gradient(180deg, #132961 0%, #2350b0 100%)',
      }}
    >
      {/* Crisp high-altitude pixel stars */}
      <div
        className="absolute inset-0 opacity-85"
        style={{
          backgroundImage:
            'radial-gradient(2px 2px at 12% 24%, rgba(255,255,255,0.85), transparent), radial-gradient(2px 2px at 28% 58%, rgba(255,255,255,0.6), transparent), radial-gradient(2px 2px at 67% 22%, rgba(255,255,255,0.8), transparent), radial-gradient(2px 2px at 84% 48%, rgba(255,255,255,0.65), transparent), radial-gradient(2px 2px at 42% 18%, rgba(255,255,255,0.5), transparent)',
        }}
      />

      {/* Full-width Y = 319 Build Limit Dashed Line anchored at exact LINE_Y */}
      <div
        className="absolute inset-x-0 z-10 border-t-2 border-dashed border-amber-300/70"
        style={{ top: LINE_Y }}
      >
        <span className="font-mono-tech absolute right-4 -top-4 text-xs font-semibold tracking-wider text-amber-200/80">
          Y = 319
        </span>
      </div>

      {/* Content wrapper aligned with page max-width */}
      <div
        className="relative z-20 mx-auto h-full max-w-5xl px-6 sm:px-10"
        style={{ opacity: ratio }}
      >
        {/* LEFT: Side-view Steve + Already-Placed Dirt Pillar pixel-locked to LINE_Y */}
        <div className="absolute inset-y-0 left-10 flex w-[48px] flex-col items-center sm:left-24">
          {/* Steve stands with his boots resting at EXACTLY y = LINE_Y (54px tall -> top = LINE_Y - 54) */}
          <div className="absolute left-0" style={{ top: LINE_Y - 54 }}>
            <svg
              width={48}
              height={54}
              viewBox="0 0 32 36"
              shapeRendering="crispEdges"
              className="pixel-crisp block overflow-visible"
            >
              {/* Back leg (darker indigo shadow for subtle side depth) */}
              <rect x="11" y="24" width="4" height="10" fill="#272270" />
              <rect x="11" y="34" width="4" height="2" fill="#474747" />

              {/* Front leg (classic Steve indigo jeans + stone-gray boot) */}
              <rect x="12" y="24" width="4" height="10" fill="#3a33a6" />
              <rect x="15" y="24" width="1" height="10" fill="#4d46c4" />
              <rect x="12" y="33" width="4" height="1" fill="#2c2685" />
              <rect x="12" y="34" width="4" height="2" fill="#6b6b6b" />
              <rect x="15" y="34" width="1" height="2" fill="#828282" />

              {/* Torso (classic Steve cyan t-shirt, side view) */}
              <rect x="12" y="12" width="4" height="12" fill="#00a6a6" />
              <rect x="15" y="12" width="1" height="12" fill="#18c2c2" />
              <rect x="12" y="12" width="1" height="12" fill="#008585" />
              <rect x="12" y="23" width="4" height="1" fill="#007070" />

              {/* Head (8×8 MC cube pitched 66° straight DOWN looking at feet & Dirt pillar!) */}
              <g transform="rotate(66 14 11)">
                {/* Skin face base */}
                <rect x="10" y="3" width="8" height="8" fill="#c69074" />
                {/* Slight cheek/jaw shading */}
                <rect x="10" y="9" width="8" height="2" fill="#b47d60" />
                {/* Classic Steve dark brown hair (top + back + sideburn) */}
                <rect x="10" y="3" width="8" height="2" fill="#382416" />
                <rect x="10" y="5" width="5" height="4" fill="#382416" />
                <rect x="10" y="5" width="2" height="6" fill="#2b1b10" />
                <rect x="15" y="5" width="1" height="2" fill="#382416" />
                {/* Side-view eye gazing straight ahead (rotated 66° -> looking straight DOWN!) */}
                <rect x="16" y="7" width="1" height="1" fill="#ffffff" />
                <rect x="17" y="7" width="1" height="1" fill="#4b3eb8" />
                {/* Nose & classic Steve goatee/mouth at chin */}
                <rect x="17" y="8" width="1" height="1" fill="#a06a50" />
                <rect x="16" y="9" width="2" height="1" fill="#5e3a27" />
                <rect x="15" y="10" width="3" height="1" fill="#4f3020" />
              </g>

              {/* Outstretched Arm angled downward holding a real vanilla Dirt block */}
              <g transform="rotate(-28 14 14)">
                {/* Short cyan sleeve */}
                <rect x="12" y="12" width="4" height="4" fill="#00b4b4" />
                <rect x="12" y="12" width="1" height="4" fill="#008c8c" />
                {/* Forearm & hand (peach skin) */}
                <rect x="12" y="16" width="4" height="8" fill="#c69074" />
                <rect x="15" y="16" width="1" height="8" fill="#d49f82" />
                <rect x="12" y="16" width="1" height="8" fill="#ab7458" />
                {/* Held vanilla Dirt block gripped in Steve's hand */}
                <image
                  href={asset('/mc-textures/strata/dirt.png')}
                  x="12"
                  y="21"
                  width="8"
                  height="8"
                  style={{ imageRendering: 'pixelated' }}
                />
                <rect
                  x="12"
                  y="21"
                  width="8"
                  height="8"
                  fill="none"
                  stroke="#1c110a"
                  strokeWidth="0.7"
                />
              </g>
            </svg>
          </div>

          {/* Placed Dirt Pillar: TOP EDGE starts at EXACTLY y = LINE_Y (flush with dashed line!) and extends seamlessly down */}
          <div
            className="absolute left-1/2 flex -translate-x-1/2 flex-col"
            style={{ top: LINE_Y }}
          >
            {[0, 1, 2].map((idx) => (
              <div
                key={idx}
                className="pixel-crisp h-[24px] w-[24px] border-x border-b border-black/55 shadow-[inset_1px_1px_0_rgba(255,255,255,0.2)] first:border-t"
                style={{
                  backgroundImage: assetUrl('/mc-textures/strata/dirt.png'),
                  backgroundSize: '24px 24px',
                }}
              />
            ))}
          </div>
        </div>

        {/* CENTER: Classic Build Limit Warning Text positioned cleanly right above the Y=319 dashed line */}
        <div
          className="absolute inset-x-0 text-center"
          style={{ top: LINE_Y - 30 }}
        >
          <span className="font-mc mc-shadow-sm text-base font-bold tracking-wide text-amber-300 sm:text-lg">
            {lang === 'zh'
              ? '建筑高度限制为 319 格'
              : 'Height limit for building is 319'}
          </span>
        </div>
      </div>
    </div>
  );
};

/**
 * Bright sunlit blocky Minecraft clouds + classic square pixel sun for the Y = 256 Hero sky!
 */
export const CloudLayer: React.FC = () => {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
      {/* Classic Minecraft square pixel sun (subtle warm glow in upper right) */}
      <div
        className="absolute right-[10%] top-12 hidden h-14 w-14 bg-[#fffbe6] opacity-90 sm:block"
        style={{
          boxShadow:
            '0 0 0 6px rgba(255, 251, 230, 0.25), 0 0 56px 18px rgba(254, 240, 138, 0.42)',
        }}
      />

      {/* Slowly drifting pure-white blocky 3D-extruded Minecraft clouds (upper band) */}
      <div className="mc-cloud-drift-slow absolute left-0 top-[9%] flex w-[200%] items-center gap-36 opacity-55">
        <div className="h-6 w-48 bg-white shadow-[0_6px_0_rgba(186,216,250,0.9)]" />
        <div className="h-7 w-72 bg-white shadow-[0_7px_0_rgba(186,216,250,0.9)]" />
        <div className="h-5 w-40 bg-white shadow-[0_5px_0_rgba(186,216,250,0.9)]" />
        <div className="h-6 w-56 bg-white shadow-[0_6px_0_rgba(186,216,250,0.9)]" />
        <div className="h-6 w-48 bg-white shadow-[0_6px_0_rgba(186,216,250,0.9)]" />
        <div className="h-7 w-72 bg-white shadow-[0_7px_0_rgba(186,216,250,0.9)]" />
      </div>

      {/* Mid-horizon fluffy blocky Minecraft clouds */}
      <div className="mc-cloud-drift-fast absolute left-0 top-[56%] flex w-[200%] items-center gap-40 opacity-45">
        <div className="h-7 w-80 bg-white shadow-[0_7px_0_rgba(173,210,250,0.85)]" />
        <div className="h-5 w-44 bg-white shadow-[0_5px_0_rgba(173,210,250,0.85)]" />
        <div className="h-6 w-64 bg-white shadow-[0_6px_0_rgba(173,210,250,0.85)]" />
        <div className="h-7 w-80 bg-white shadow-[0_7px_0_rgba(173,210,250,0.85)]" />
        <div className="h-5 w-44 bg-white shadow-[0_5px_0_rgba(173,210,250,0.85)]" />
      </div>

      {/* Lower cloud deck brushing the mountain peaks */}
      <div className="mc-cloud-drift-slow absolute left-0 bottom-4 flex w-[200%] items-center gap-28 opacity-40">
        <div className="h-8 w-96 bg-white/95 shadow-[0_6px_0_rgba(203,225,250,0.9)]" />
        <div className="h-6 w-52 bg-white/95 shadow-[0_5px_0_rgba(203,225,250,0.9)]" />
        <div className="h-8 w-80 bg-white/95 shadow-[0_6px_0_rgba(203,225,250,0.9)]" />
        <div className="h-8 w-96 bg-white/95 shadow-[0_6px_0_rgba(203,225,250,0.9)]" />
      </div>

      {/* Subtle ambient pixel Minecraft Parrot gliding quietly across the upper sky */}
      <div className="mc-parrot-fly absolute left-0 top-[22%] hidden sm:block">
        <svg
          width={28}
          height={20}
          viewBox="0 0 14 10"
          shapeRendering="crispEdges"
          className="pixel-crisp drop-shadow-[0_3px_6px_rgba(16,37,84,0.35)]"
        >
          {/* Tail feathers */}
          <rect x="0" y="5" width="3" height="2" fill="#2563eb" />
          <rect x="2" y="4" width="2" height="2" fill="#ef4444" />
          {/* Body */}
          <rect x="4" y="4" width="5" height="3" fill="#dc2626" />
          {/* Raised wing (gold & blue tip) */}
          <rect x="5" y="1" width="3" height="3" fill="#facc15" />
          <rect x="4" y="0" width="2" height="2" fill="#2563eb" />
          {/* Head & crest */}
          <rect x="9" y="2" width="3" height="4" fill="#ef4444" />
          <rect x="10" y="1" width="2" height="1" fill="#ef4444" />
          {/* Eye & beak */}
          <rect x="11" y="3" width="1" height="1" fill="#0f172a" />
          <rect x="12" y="4" width="2" height="2" fill="#cbd5e1" />
        </svg>
      </div>
    </div>
  );
};

/**
 * Vibrant pixel-stepped organic block-interleaving geological seam between two vertical world strata.
 * Uses a deterministic 16px-aligned stepped pixel mask so real Minecraft blocks interlock cleanly!
 */
interface StratumSeamProps {
  topTexture?: string;
  bottomTexture: string;
  topTint?: string;
  bottomTint?: string;
  topOpacity?: number;
  bottomOpacity?: number;
  accentBlockColor?: string;
  accentSecondaryColor?: string; // e.g. deeper grass lip or icy frost edge
  heightPx?: number;
  seed?: number;
}

export const StratumSeam: React.FC<StratumSeamProps> = ({
  topTexture,
  bottomTexture,
  topTint = '#090a0f',
  bottomTint = '#090a0f',
  topOpacity = 0.4,
  bottomOpacity = 0.72,
  accentBlockColor,
  accentSecondaryColor,
  heightPx = 80,
  seed = 1,
}) => {
  const cols = 32;
  const patternWidth = cols * 16; // 512px repeating organic terrain ridge
  const totalRows = Math.max(4, Math.round(heightPx / 16));
  const heights = Array.from({ length: cols }, (_, i) => {
    const v = Math.sin(i * 1.15 + seed * 3.7) * 0.5 + Math.cos(i * 2.4 + seed * 1.3) * 0.5;
    if (totalRows >= 5) {
      return v > 0.35 ? 4 : v > -0.08 ? 3 : v > -0.45 ? 2 : 1;
    }
    return v > 0.32 ? 3 : v > -0.28 ? 2 : 1;
  });

  const ditherBlocks = Array.from({ length: cols }, (_, i) => {
    const h = heights[i];
    const hash = Math.abs(Math.sin((i + 1) * 19.3 + seed * 7.1));
    return { col: i, ridgeRow: totalRows - h, scatterAbove: hash > 0.64 };
  });

  const maskId = `seam-mask-${seed}`;

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none relative w-full overflow-hidden select-none"
      style={{
        height: heightPx,
        background: `linear-gradient(180deg, ${topTint} 0%, ${bottomTint} 100%)`,
      }}
    >
      {/* Top stratum texture descending into the seam */}
      {topTexture && (
        <div
          className="absolute inset-0"
          style={{
            backgroundImage: assetUrl(topTexture),
            backgroundRepeat: 'repeat',
            backgroundSize: '64px 64px',
            imageRendering: 'pixelated',
            opacity: topOpacity,
            maskImage: 'linear-gradient(180deg, black 15%, transparent 92%)',
            WebkitMaskImage: 'linear-gradient(180deg, black 15%, transparent 92%)',
          }}
        />
      )}

      {/* Pixelated interlocking bottom-stratum blocks rising organically */}
      <svg
        className="pixel-crisp absolute inset-0 h-full w-full"
        preserveAspectRatio="none"
      >
        <defs>
          <pattern
            id={`bot-tex-${seed}`}
            patternUnits="userSpaceOnUse"
            width="64"
            height="64"
          >
            <image
              href={asset(bottomTexture)}
              width="64"
              height="64"
              style={{ imageRendering: 'pixelated' }}
            />
          </pattern>
          <pattern
            id={maskId}
            patternUnits="userSpaceOnUse"
            width={patternWidth}
            height={heightPx}
          >
            {ditherBlocks.map(({ col, ridgeRow, scatterAbove }) => (
              <g key={col}>
                <rect
                  x={col * 16}
                  y={ridgeRow * 16}
                  width="16"
                  height={(totalRows - ridgeRow) * 16}
                  fill="white"
                />
                {scatterAbove && ridgeRow > 0 && (
                  <rect
                    x={col * 16}
                    y={(ridgeRow - 1) * 16}
                    width="16"
                    height="16"
                    fill="white"
                    opacity="0.72"
                  />
                )}
              </g>
            ))}
          </pattern>
          <mask id={`use-${maskId}`}>
            <rect width="100%" height={heightPx} fill={`url(#${maskId})`} />
          </mask>
        </defs>

        {/* Solid base tint inside stepped pixel silhouette so biome color pops cleanly */}
        <rect
          width="100%"
          height={heightPx}
          fill={bottomTint}
          mask={`url(#use-${maskId})`}
        />

        {/* Real pixelated vanilla block texture masked cleanly into the stepped ridge */}
        <rect
          width="100%"
          height={heightPx}
          fill={`url(#bot-tex-${seed})`}
          mask={`url(#use-${maskId})`}
          opacity={bottomOpacity}
        />

        {/* Crisp Minecraft two-tone pixel cap (e.g. bright snow cap, grass turf overhang, glowing cyan sculk, molten ember lip) */}
        {accentBlockColor && (
          <g>
            <pattern
              id={`cap-${seed}`}
              patternUnits="userSpaceOnUse"
              width={patternWidth}
              height={heightPx}
            >
              {ditherBlocks.map(({ col, ridgeRow }) => (
                <g key={col}>
                  <rect
                    x={col * 16}
                    y={ridgeRow * 16}
                    width="16"
                    height="10"
                    fill={accentBlockColor}
                    opacity="0.92"
                  />
                  {accentSecondaryColor && (
                    <rect
                      x={col * 16}
                      y={ridgeRow * 16 + 10}
                      width="16"
                      height="6"
                      fill={accentSecondaryColor}
                      opacity="0.85"
                    />
                  )}
                </g>
              ))}
            </pattern>
            <rect width="100%" height={heightPx} fill={`url(#cap-${seed})`} />
          </g>
        )}
      </svg>
    </div>
  );
};

/**
 * Right-edge vertical Minecraft Y-altitude ruler (#2 Easter Egg).
 * Uses a high-contrast frosted obsidian pill so it reads effortlessly over both bright sky/snow and deep caves!
 */
interface DepthRulerProps {
  depth: WorldDepthState;
  lang: 'en' | 'zh';
  onPeekLimit: () => void;
}

export const DepthRuler: React.FC<DepthRulerProps> = ({ depth, lang, onPeekLimit }) => {
  const scrollToLayer = (sectionId: string) => {
    if (sectionId === 'hero') {
      window.scrollTo({ top: 0, behavior: 'smooth' });
      return;
    }
    document.getElementById(sectionId)?.scrollIntoView({ behavior: 'smooth' });
  };

  return (
    <aside
      aria-label="Minecraft Y Depth Ruler"
      className="fixed right-3 top-1/2 z-40 hidden -translate-y-1/2 flex-col items-end gap-2 select-none xl:flex"
    >
      {/* Live Y Altitude Readout */}
      <button
        type="button"
        onClick={onPeekLimit}
        title={lang === 'zh' ? '点击预览 Y=320 建筑高度限制彩蛋' : 'Click to peek Y=320 Build Limit'}
        className="font-mono-tech rounded-[2px] border border-white/25 bg-[#0b101d]/85 px-2.5 py-1.5 text-right text-xs shadow-lg backdrop-blur-md transition hover:border-amber-300/70"
      >
        <div className="font-bold text-white">
          Y <span className={depth.y >= 319 ? 'text-amber-300' : 'text-sky-200'}>{depth.y}</span>
        </div>
        <div className="text-xs text-zinc-300">
          {lang === 'zh' ? depth.stratum.nameZh : depth.stratum.nameEn}
        </div>
      </button>

      {/* Razor-slim Vertical Track + Clickable Stratum Ticks (labels float cleanly to the left on hover / 2xl) */}
      <div className="relative flex flex-col items-center gap-3 rounded-full border border-white/20 bg-[#0b101d]/72 px-2 py-3 shadow-lg backdrop-blur-md">
        <div className="pointer-events-none absolute bottom-3.5 left-1/2 top-3.5 w-px -translate-x-1/2 bg-white/25" />

        {WORLD_STRATA.map((s) => {
          const active = depth.stratum.id === s.id;
          return (
            <button
              key={s.id}
              type="button"
              onClick={() => scrollToLayer(s.sectionId)}
              aria-label={`${lang === 'zh' ? s.nameZh : s.nameEn} Y=${s.yTarget}`}
              className="group relative flex items-center justify-center focus:outline-none"
            >
              <span
                className={`font-mono-tech pointer-events-none absolute right-full mr-3 whitespace-nowrap rounded border border-white/20 bg-[#0b101d]/92 px-2 py-0.5 text-xs shadow-md transition ${
                  active
                    ? 'text-white opacity-0 group-hover:opacity-100 2xl:opacity-100'
                    : 'text-zinc-200 opacity-0 group-hover:opacity-100'
                }`}
              >
                {lang === 'zh' ? s.nameZh : s.nameEn} · {s.yTarget}
              </span>
              <span
                className={`relative z-10 block h-2.5 w-2.5 rounded-[1px] border transition-all ${
                  active
                    ? 'scale-125 border-white bg-white shadow-[0_0_10px_rgba(255,255,255,0.9)]'
                    : 'border-white/55 bg-[#0b101d] group-hover:border-white group-hover:scale-110'
                }`}
              />
            </button>
          );
        })}
      </div>
    </aside>
  );
};
