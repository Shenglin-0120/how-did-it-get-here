import React, { useEffect, useState } from 'react';
import type { WorldDepthState } from './WorldStrata';

interface F3OverlayProps {
  enabled: boolean;
  lang: 'en' | 'zh';
  depth: WorldDepthState;
  onClose: () => void;
}

const SECTION_IDS = ['mechanism', 'showcase', 'tree', 'rules', 'leaderboard', 'resources'];

/**
 * Authentic Minecraft Java Edition F3 Debug Screen HUD overlay.
 * Syncs live with real browser FPS, cursor X/Z, scroll-driven Minecraft Y altitude, and current Biome.
 */
export const F3Overlay: React.FC<F3OverlayProps> = ({ enabled, lang, depth, onClose }) => {
  const [fps, setFps] = useState(60);
  const [cursor, setCursor] = useState({ x: 720, y: 450 });
  const [scrollY, setScrollY] = useState(0);
  const [viewport, setViewport] = useState({ w: 1440, h: 900 });
  const [section, setSection] = useState('hero');

  useEffect(() => {
    if (!enabled) return;

    let frames = 0;
    let lastTime = performance.now();
    let rafId = 0;

    const tick = (now: number) => {
      frames += 1;
      if (now - lastTime >= 450) {
        setFps(Math.min(240, Math.round((frames * 1000) / (now - lastTime))));
        frames = 0;
        lastTime = now;
      }
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);

    const onMouse = (e: MouseEvent) => setCursor({ x: e.clientX, y: e.clientY });
    const updateScroll = () => {
      const sy = Math.round(window.scrollY);
      setScrollY(sy);
      let current = 'hero';
      for (const id of SECTION_IDS) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top <= 240) {
          current = id;
        }
      }
      setSection(current);
    };
    const onResize = () => setViewport({ w: window.innerWidth, h: window.innerHeight });

    updateScroll();
    onResize();
    window.addEventListener('mousemove', onMouse, { passive: true });
    window.addEventListener('scroll', updateScroll, { passive: true });
    window.addEventListener('resize', onResize, { passive: true });

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('mousemove', onMouse);
      window.removeEventListener('scroll', updateScroll);
      window.removeEventListener('resize', onResize);
    };
  }, [enabled]);

  if (!enabled) return null;

  const lineCls =
    'inline-block bg-[#181a24]/82 px-1.5 py-[1px] text-[#f3f4f8] shadow-[1px_1px_0_rgba(0,0,0,0.85)] backdrop-blur-[2px]';

  return (
    <div
      aria-label="Minecraft F3 Debug Screen"
      className="font-mono-tech pointer-events-none fixed inset-x-0 top-[68px] z-40 px-3 text-xs leading-[1.55] sm:px-5 sm:text-xs"
    >
      <div className="mx-auto flex max-w-[1600px] items-start justify-between gap-4">
        {/* Left HUD column */}
        <div className="flex flex-col items-start gap-[2px]">
          <span className={lineCls}>
            Minecraft Java 26.4.1 (<span className="text-emerald-300">GetHere/vanilla</span>)
          </span>
          <span className={lineCls}>
            <span className="text-amber-300">{fps} fps</span> · 48kHz stereo · B: 127 advancements
          </span>
          <span className={`${lineCls} mt-1`}>
            XYZ: <span className="text-sky-300">{cursor.x.toFixed(1)}</span> /{' '}
            <span className="text-emerald-300">{depth.y.toFixed(1)}</span> /{' '}
            <span className="text-purple-300">{cursor.y.toFixed(1)}</span>
          </span>
          <span className={lineCls}>
            Biome:{' '}
            <span className="text-purple-200">{depth.stratum.biomeId}</span>{' '}
            <span className="text-zinc-400">
              ({lang === 'zh' ? depth.stratum.nameZh : depth.stratum.nameEn})
            </span>
          </span>
          <span className={lineCls}>
            Facing: <span className="text-amber-200">{lang === 'zh' ? 'zh_CN (为什么会变成这样呢？)' : 'en_US (How Did It Get Here?)'}</span>
          </span>
          <span className={lineCls}>
            Targeted Section: <span className="text-emerald-300">#{section}</span>
          </span>
          <span className={`${lineCls} mt-1 text-zinc-300`}>
            {lang === 'zh'
              ? '提示：按 [F3] 关闭 · 保留原版界面与调试屏，由智能体自主决定是否使用'
              : 'Press [F3] to hide · Vanilla HUD & debug screen left as-is for agents to use'}
          </span>
        </div>

        {/* Right HUD column */}
        <div className="hidden flex-col items-end gap-[2px] text-right md:flex">
          <span className={lineCls}>
            Client: <span className="text-emerald-300">Vanilla Java Edition (Lightweight GPU ~410 MB VRAM)</span>
          </span>
          <span className={lineCls}>
            IPC: <span className="text-sky-300">fb.shm (1280×720) · audio.shm · input.sock</span>
          </span>
          <span className={lineCls}>
            Sandbox: <span className="text-amber-300">Offline Rust / C / C++ / Python</span>
          </span>
          <span className={lineCls}>
            Clock: <span className="text-fuchsia-300">Unified Wall-Clock (Pause Ratio Logged)</span>
          </span>
          <span className={`${lineCls} mt-1`}>
            Display: {viewport.w}×{viewport.h} · Scroll {scrollY}px
          </span>
          <button
            type="button"
            onClick={onClose}
            className="pointer-events-auto mt-1 rounded border border-white/25 bg-[#181a24]/90 px-2 py-0.5 text-xs font-semibold text-amber-200 transition hover:border-amber-300 hover:bg-amber-500/20"
          >
            [F3] {lang === 'zh' ? '关闭调试屏' : 'Close HUD'}
          </button>
        </div>
      </div>
    </div>
  );
};
