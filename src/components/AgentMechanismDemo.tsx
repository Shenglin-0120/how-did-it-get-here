import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Pause, Play, X } from 'lucide-react';
import { ASTRA_REAL_MINE_SCRIPT, formatWallClock } from '../data/benchmarkRuns';
import { PixelIcon } from './PixelIcons';
import { SectionHeading } from './SectionHeading';
import { asset, assetUrl } from '../lib/asset';

interface Props {
  lang: 'en' | 'zh';
}

type DemoMode = 'direct' | 'tool';
type ToolPhase = 'write' | 'run' | 'inspect';

const PSEUDO_LINES = [
  'hold("W")',
  'hold("MouseLeft")',
  'while elapsed() < 10:',
  '    sleep(0.18)',
  '    frame = read_screen()',
  '    if color_changed(frame):',
  '        break',
  'release_all()',
  'save_image(brighten(frame))',
];

const TUNNEL_FRAMES = [
  asset('/replays/mining_demo/step_0.jpg'),
  asset('/replays/mining_demo/step_1.jpg'),
  asset('/replays/mining_demo/step_2.jpg'),
  asset('/replays/mining_demo/step_3.jpg'),
];

/**
 * Authentic Minecraft Pixel-Art Steve representing the Agent!
 * Dynamically reflects observing, thinking, typing code (with Book & Quill),
 * acting directly (swinging pickaxe), and watching his self-built tool execute.
 */
const PixelSteveAgent: React.FC<{
  state: 'observing' | 'thinking' | 'typing' | 'acting' | 'watching';
}> = ({ state }) => {
  return (
    <div className="relative flex flex-col items-center">
      {/* Crisp Minecraft-style state bubble above Steve's head */}
      <div className="mb-1.5 flex h-6 items-center justify-center">
        {state === 'thinking' && (
          <span className="font-mono-tech inline-flex items-center gap-1 rounded-[2px] border-2 border-[#12161f] bg-[#2a3140] px-2 py-0.5 text-xs font-bold text-sky-200 shadow-[inset_1px_1px_0_rgba(255,255,255,0.2)]">
            •••
          </span>
        )}
        {state === 'typing' && (
          <span className="inline-flex items-center gap-1 rounded-[2px] border-2 border-[#12161f] bg-[#203329] px-1.5 py-0.5 text-xs font-bold text-emerald-200 shadow-[inset_1px_1px_0_rgba(255,255,255,0.2)]">
            <PixelIcon icon="book_and_quill" size={14} />
            <span className="font-mono-tech">mine.py</span>
          </span>
        )}
        {state === 'acting' && (
          <span className="inline-flex items-center gap-1 rounded-[2px] border-2 border-[#12161f] bg-[#3b2f14] px-1.5 py-0.5 text-xs font-bold text-amber-200 shadow-[inset_1px_1px_0_rgba(255,255,255,0.2)]">
            <PixelIcon icon="stone_pickaxe" size={14} />
            <span className="font-mono-tech">W + LMB</span>
          </span>
        )}
        {state === 'watching' && (
          <span className="inline-flex items-center gap-1 rounded-[2px] border-2 border-[#12161f] bg-[#1c3326] px-1.5 py-0.5 text-xs font-bold text-emerald-300 shadow-[inset_1px_1px_0_rgba(255,255,255,0.2)]">
            <PixelIcon icon="crafter" size={14} />
            <span className="font-mono-tech">AUTO</span>
          </span>
        )}
        {state === 'observing' && (
          <span className="inline-flex items-center gap-1 rounded-[2px] border-2 border-[#12161f] bg-[#1a2b3d] px-1.5 py-0.5 text-xs font-bold text-sky-200 shadow-[inset_1px_1px_0_rgba(255,255,255,0.2)]">
            <PixelIcon icon="ender_eye" size={14} />
          </span>
        )}
      </div>

      {/* Classic Steve pixel figure (front-3/4 view matching MC vanilla skin colors!) */}
      <svg
        width={80}
        height={92}
        viewBox="0 0 26 30"
        shapeRendering="crispEdges"
        className="pixel-crisp overflow-visible drop-shadow-[0_4px_0_rgba(0,0,0,0.45)]"
      >
        {/* === HEAD (8×8 Steve face, slight shadow on left edge for boxy 3D feel) === */}
        {/* Skin base */}
        <rect x="9" y="1" width="8" height="8" fill="#c69074" />
        <rect x="9" y="1" width="1" height="8" fill="#b37b5f" />
        {/* Hair (classic dark brown top + sideburns) */}
        <rect x="9" y="1" width="8" height="2" fill="#382416" />
        <rect x="9" y="3" width="1" height="2" fill="#2b1b10" />
        <rect x="16" y="3" width="1" height="2" fill="#382416" />
        {/* Eyes (white sclera + classic Steve indigo-blue iris, looking slightly right toward MC screen) */}
        <rect x="10" y="5" width="1" height="1" fill="#ffffff" />
        <rect x="11" y="5" width="1" height="1" fill="#4b3eb8" />
        <rect x="14" y="5" width="1" height="1" fill="#ffffff" />
        <rect x="15" y="5" width="1" height="1" fill="#4b3eb8" />
        {/* Nose & classic Steve goatee/smile */}
        <rect x="12" y="6" width="2" height="1" fill="#a87056" />
        <rect x="11" y="7" width="4" height="1" fill="#5e3a27" />
        <rect x="11" y="8" width="1" height="1" fill="#4f3020" />
        <rect x="14" y="8" width="1" height="1" fill="#4f3020" />
        <rect x="12" y="8" width="2" height="1" fill="#9c664c" />

        {/* === TORSO (8×10 classic Steve cyan-teal shirt with pixel collar & shading) === */}
        <rect x="9" y="9" width="8" height="10" fill="#00a8a8" />
        <rect x="9" y="9" width="1" height="10" fill="#008787" />
        <rect x="16" y="9" width="1" height="10" fill="#18c2c2" />
        {/* Collar V-notch */}
        <rect x="12" y="9" width="2" height="1" fill="#b37b5f" />
        {/* Hem shadow */}
        <rect x="9" y="18" width="8" height="1" fill="#007373" />

        {/* === LEFT ARM (3×10) === */}
        <g className={state === 'typing' ? 'animate-bot-type' : undefined}>
          <rect x="6" y="9" width="3" height="4" fill="#009494" />
          <rect x="6" y="13" width="3" height="6" fill="#bd876b" />
          <rect x="6" y="13" width="1" height="6" fill="#a67258" />
        </g>

        {/* === RIGHT ARM (3×10, animated when typing or swinging pickaxe!) === */}
        <g
          className={state === 'typing' || state === 'acting' ? 'animate-bot-type' : undefined}
          style={{ animationDelay: state === 'typing' ? '130ms' : '0ms' }}
        >
          <rect x="17" y="9" width="3" height="4" fill="#00b5b5" />
          <rect x="17" y="13" width="3" height="6" fill="#c69074" />
          <rect x="19" y="13" width="1" height="6" fill="#d49f82" />
          {/* Held vanilla item in Steve's hand depending on state! */}
          {state === 'acting' && (
            <image
              href={asset('/mc-icons/stone_pickaxe.png')}
              x="18"
              y="11"
              width="7"
              height="7"
              style={{ imageRendering: 'pixelated' }}
            />
          )}
          {state === 'typing' && (
            <image
              href={asset('/mc-icons/book_and_quill.png')}
              x="18"
              y="13"
              width="6"
              height="6"
              style={{ imageRendering: 'pixelated' }}
            />
          )}
        </g>

        {/* === LEGS (classic Steve indigo jeans + gray boots) === */}
        {/* Left leg */}
        <rect x="9" y="19" width="4" height="9" fill="#322c91" />
        <rect x="9" y="19" width="1" height="9" fill="#262175" />
        {/* Right leg */}
        <rect x="13" y="19" width="4" height="9" fill="#3d36ad" />
        <rect x="16" y="19" width="1" height="9" fill="#4f48c9" />
        {/* Center seam */}
        <rect x="12" y="21" width="1" height="7" fill="#231e69" />
        {/* Boots */}
        <rect x="9" y="28" width="4" height="2" fill="#5c5c5c" />
        <rect x="13" y="28" width="4" height="2" fill="#707070" />
      </svg>
    </div>
  );
};

/**
 * Pixel Block Particle Stream (Diamond-Blue = Screen/Audio, Gold = Keyboard/Mouse)
 */
const ParticleStream: React.FC<{
  direction: 'left' | 'right';
  color: 'blue' | 'gold';
  active: boolean;
  label: string;
}> = ({ direction, color, active, label }) => {
  const colorMap = {
    blue: {
      dot: 'bg-[#38bdf8] border border-[#0284c7] shadow-[0_0_6px_rgba(56,189,248,0.8)]',
      track: 'border-[#38bdf8]/40 bg-[#0d1c29]',
      text: 'text-sky-300',
    },
    gold: {
      dot: 'bg-[#facc15] border border-[#ca8a04] shadow-[0_0_6px_rgba(250,204,21,0.85)]',
      track: 'border-[#facc15]/40 bg-[#241e0d]',
      text: 'text-amber-300',
    },
  }[color];

  return (
    <div className="flex flex-col items-center gap-1">
      <span className={`font-mono-tech text-xs font-bold ${colorMap.text}`}>
        {direction === 'left' ? `◀ ${label}` : `${label} ▶`}
      </span>
      <div
        className={`relative h-3.5 w-[106px] overflow-hidden rounded-[2px] border ${colorMap.track}`}
      >
        {active &&
          [0, 1, 2, 3].map((i) => (
            <span
              key={i}
              className={`absolute top-0.5 h-2 w-2 ${colorMap.dot} ${
                direction === 'right' ? 'animate-flow-right' : 'animate-flow-left'
              }`}
              style={{ animationDelay: `${i * 280}ms` }}
            />
          ))}
      </div>
    </div>
  );
};

/**
 * Authentic Minecraft Beveled Stone Keycaps (WASD) + Blocky Pixel Mouse
 */
const McKeyboardMouse: React.FC<{ wDown: boolean; lmbDown: boolean; lang: 'en' | 'zh' }> = ({
  wDown,
  lmbDown,
  lang,
}) => {
  const keyBase =
    'font-mc flex h-7 w-7 items-center justify-center rounded-[2px] border-2 text-xs font-bold transition-all duration-100';
  const inactiveKey =
    'border-[#14171f] bg-[#4a5261] text-[#e2e8f0] shadow-[inset_2px_2px_0_rgba(255,255,255,0.28),inset_-2px_-2px_0_rgba(0,0,0,0.45)]';
  const activeKey =
    'translate-y-[1px] border-[#422006] bg-[#facc15] text-[#1c1104] shadow-[inset_2px_2px_0_rgba(255,255,255,0.65),inset_-2px_-2px_0_rgba(180,83,9,0.7),0_0_12px_rgba(250,204,21,0.7)]';

  return (
    <div className="flex items-center justify-center gap-4">
      {/* WASD Beveled MC Keycaps */}
      <div className="flex flex-col items-center gap-1">
        <div className={`${keyBase} ${wDown ? activeKey : inactiveKey}`}>W</div>
        <div className="flex gap-1">
          <div className={`${keyBase} ${inactiveKey}`}>A</div>
          <div className={`${keyBase} ${inactiveKey}`}>S</div>
          <div className={`${keyBase} ${inactiveKey}`}>D</div>
        </div>
      </div>

      {/* Blocky Pixel Minecraft Mouse */}
      <div className="flex flex-col items-center gap-1">
        <div className="relative h-14 w-10 overflow-hidden rounded-[3px] border-2 border-[#14171f] bg-[#4a5261] shadow-[inset_2px_2px_0_rgba(255,255,255,0.24),inset_-2px_-2px_0_rgba(0,0,0,0.5)]">
          <div className="grid h-6 grid-cols-2 border-b-2 border-[#14171f]">
            <div
              className={`border-r-2 border-[#14171f] transition-colors duration-100 ${
                lmbDown
                  ? 'bg-[#facc15] shadow-[inset_1px_1px_0_rgba(255,255,255,0.7)]'
                  : 'bg-[#5c6575]'
              }`}
            />
            <div className="bg-[#5c6575]" />
          </div>
          <div className="mx-auto mt-1.5 h-2.5 w-1.5 bg-[#1e232e]" />
        </div>
        <span className="font-mono-tech text-xs font-semibold text-zinc-300">
          {lmbDown ? (
            <span className="text-amber-300">{lang === 'zh' ? '左键按住' : 'LMB Hold'}</span>
          ) : lang === 'zh' ? (
            '鼠标'
          ) : (
            'Mouse'
          )}
        </span>
      </div>
    </div>
  );
};

export const AgentMechanismDemo: React.FC<Props> = ({ lang }) => {
  const [mode, setMode] = useState<DemoMode>('tool');
  const [playing, setPlaying] = useState(true);
  const [tick, setTick] = useState(0);
  const [wallSeconds, setWallSeconds] = useState(2258); // Authentic 00:37:38 from Astra's mine run
  const [showRealScript, setShowRealScript] = useState(false);
  const sectionRef = useRef<HTMLElement | null>(null);
  const [inView, setInView] = useState(true);

  // Pause the whole simulation while the section is off-screen
  useEffect(() => {
    const el = sectionRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver((entries) => setInView(entries[0]?.isIntersecting ?? true), {
      threshold: 0.1,
    });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  // Close real-script modal on Escape
  useEffect(() => {
    if (!showRealScript) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShowRealScript(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [showRealScript]);

  useEffect(() => {
    if (!playing || !inView) return;
    const id = window.setInterval(() => {
      setTick((t) => t + 1);
      setWallSeconds((s) => (s >= 10800 ? 2258 : s + 1));
    }, 420);
    return () => window.clearInterval(id);
  }, [playing, inView]);

  const switchMode = (next: DemoMode) => {
    setMode(next);
    setTick(0);
  };

  // --- MODE 1: DIRECT CONTROL CYCLE ---
  const directStep = tick % 14;
  const directBotState: 'observing' | 'thinking' | 'acting' =
    directStep <= 2 || directStep >= 11
      ? 'observing'
      : directStep <= 6
        ? 'thinking'
        : 'acting';
  const directW = directStep >= 7 && directStep <= 10;
  const directLmb = directStep >= 7 && directStep <= 10;
  const directFrameIdx = Math.floor((tick / 14) % 2);

  // --- MODE 2: TOOL BUILDING CYCLE (3 vivid phases) ---
  const toolStep = tick % 28;
  const toolPhase: ToolPhase =
    toolStep <= 9 ? 'write' : toolStep <= 21 ? 'run' : 'inspect';

  const visibleCodeLines =
    toolPhase === 'write' ? Math.min(PSEUDO_LINES.length, toolStep + 1) : PSEUDO_LINES.length;

  let activeCodeLine = -1;
  if (toolPhase === 'write') {
    activeCodeLine = Math.min(PSEUDO_LINES.length - 1, toolStep);
  } else if (toolPhase === 'run') {
    const runBeat = toolStep - 10;
    const runSequence = [0, 1, 2, 3, 4, 5, 3, 4, 5, 3, 4, 6];
    activeCodeLine = runSequence[runBeat] ?? 4;
  } else {
    const inspectBeat = toolStep - 22;
    activeCodeLine = inspectBeat === 0 ? 7 : 8;
  }

  const toolBotState: 'typing' | 'watching' | 'observing' =
    toolPhase === 'write' ? 'typing' : toolPhase === 'run' ? 'watching' : 'observing';

  const toolReadingScreen = toolPhase === 'run' && (activeCodeLine === 4 || activeCodeLine === 5);
  const toolDigging = toolPhase === 'run';
  const toolBrightened = toolPhase === 'inspect' && toolStep >= 23;
  const toolTunnelFrameIdx =
    toolPhase === 'write'
      ? 0
      : toolPhase === 'run'
        ? Math.min(3, Math.floor((toolStep - 10) / 3))
        : 3;

  const isWDown = mode === 'direct' ? directW : toolDigging;
  const isLmbDown = mode === 'direct' ? directLmb : toolDigging;
  const currentScreenSrc =
    mode === 'direct'
      ? TUNNEL_FRAMES[directFrameIdx]
      : toolBrightened
        ? asset('/replays/mining_demo/brightened.jpg')
        : TUNNEL_FRAMES[toolTunnelFrameIdx];

  const isRawDarkCave = !(mode === 'tool' && toolBrightened);

  // Blocks mined so far: the visible payoff of writing a tool vs. pressing keys by hand
  const blocksMined =
    mode === 'direct'
      ? Math.floor(tick / 14) + (directStep >= 10 ? 1 : 0)
      : Math.floor(tick / 28) * 12 +
        (toolPhase === 'run' ? toolStep - 9 : toolPhase === 'inspect' ? 12 : 0);

  const botStatusText = (() => {
    if (mode === 'direct') {
      if (directBotState === 'observing') return lang === 'zh' ? '看一眼画面' : 'Looking at the screen';
      if (directBotState === 'thinking') return lang === 'zh' ? '想一想……' : 'Thinking…';
      return lang === 'zh' ? '按一下 W + 左键' : 'Press W + left click';
    }
    if (toolPhase === 'write') return lang === 'zh' ? '在写 mine.py' : 'Writing mine.py';
    if (toolPhase === 'run') return lang === 'zh' ? '脚本在替它挖' : 'Script is digging';
    return lang === 'zh' ? '看脚本交回的截图' : 'Checking the result';
  })();

  // Authentic Minecraft Stone-Button Style helpers
  const mcBtnBase =
    'font-mc inline-flex items-center gap-2 rounded-[3px] border-2 px-4 py-2 text-xs font-bold tracking-wide transition active:translate-y-[1px] sm:text-sm';
  const mcBtnIdle =
    'border-[#1b1f27] bg-[#4c5360] text-[#e5e7eb] shadow-[inset_2px_2px_0_rgba(255,255,255,0.28),inset_-2px_-2px_0_rgba(0,0,0,0.45)] hover:bg-[#5a6373] hover:text-white';
  const mcBtnGold =
    'border-[#422006] bg-[#eab308] text-[#1c1104] shadow-[inset_2px_2px_0_rgba(255,255,255,0.55),inset_-2px_-2px_0_rgba(161,98,7,0.75)]';
  const mcBtnEmerald =
    'border-[#14532d] bg-[#22c55e] text-[#052e16] shadow-[inset_2px_2px_0_rgba(255,255,255,0.48),inset_-2px_-2px_0_rgba(21,128,61,0.75)]';

  return (
    <section ref={sectionRef} id="mechanism" className="relative py-20 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          lang={lang}
          tone="light"
          icon="stone_pickaxe"
          advZh="获得升级"
          advEn="Getting an Upgrade"
          title={lang === 'en' ? 'Agents Build Their Own Tools' : '智能体给自己造工具'}
          desc={
            lang === 'en'
              ? 'Mining by hand is slow: look, think, press a key, repeat. So it spends a little time writing a script — then the script digs on its own and stops to report when something changes. Coding time counts toward the same three hours.'
              : '手动挖矿太慢：看一眼、想一想、按一下，再重复。于是它花点时间写了个脚本，脚本自己往前挖，遇到变化就停下来汇报。写代码的时间，同样算在三小时里。'
          }
          right={
            <div className="inline-flex shrink-0 flex-wrap gap-2">
              <button
                type="button"
                onClick={() => switchMode('direct')}
                className={`${mcBtnBase} ${mode === 'direct' ? mcBtnGold : mcBtnIdle}`}
              >
                <PixelIcon icon="stone_pickaxe" size={18} />
                <span>{lang === 'zh' ? '手动操作' : 'By Hand'}</span>
              </button>
              <button
                type="button"
                onClick={() => switchMode('tool')}
                className={`${mcBtnBase} ${mode === 'tool' ? mcBtnEmerald : mcBtnIdle}`}
              >
                <PixelIcon icon="book_and_quill" size={18} />
                <span>{lang === 'zh' ? '写个脚本' : 'Write a Script'}</span>
              </button>
            </div>
          }
        />

        {/* Authentic Minecraft Deepslate-Brick Beveled GUI Window */}
        <div
          className="relative overflow-hidden rounded-[4px] border-[3px] border-[#181c24] bg-[#242933] text-zinc-100 shadow-[inset_2px_2px_0_rgba(255,255,255,0.18),inset_-2px_-2px_0_rgba(0,0,0,0.65),0_16px_40px_rgba(15,23,42,0.32)]"
          style={{
            backgroundImage: `linear-gradient(rgba(26, 30, 38, 0.88), rgba(20, 23, 30, 0.92)), ${assetUrl('/mc-textures/deepslate_bricks.png')}`,
            backgroundSize: 'auto, 48px 48px',
            imageRendering: 'pixelated',
          }}
        >
          {/* MC Top HUD Strip: Shared Wall Clock + Pixel Color Legend + Pause */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b-2 border-[#12151c] bg-[#1b2029]/90 px-4 py-3 sm:px-5">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <span className="font-mono-tech inline-flex items-center gap-2 rounded-[2px] border-2 border-[#101319] bg-[#131720] px-2.5 py-1 font-bold text-white shadow-[inset_1px_1px_0_rgba(0,0,0,0.7)]">
                <span className="h-2 w-2 bg-red-500 shadow-[0_0_6px_#ef4444]" />
                {lang === 'zh' ? '倒计时' : 'Clock'}{' '}
                <span className="text-amber-300">{formatWallClock(wallSeconds)}</span>
                <span className="text-zinc-500">/ 03:00:00</span>
              </span>

              <span className="hidden items-center gap-3 text-xs text-zinc-300 md:inline-flex">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 border border-[#0284c7] bg-[#38bdf8]" />
                  {lang === 'zh' ? '画面与声音' : 'Screen & sound'}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 border border-[#ca8a04] bg-[#facc15]" />
                  {lang === 'zh' ? '键鼠' : 'Keys & mouse'}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 border border-[#15803d] bg-[#22c55e]" />
                  {lang === 'zh' ? '正在执行' : 'Running line'}
                </span>
              </span>
            </div>

            <div className="flex items-center gap-2">
              <span className="font-mono-tech rounded-[2px] border border-white/10 bg-black/35 px-2 py-0.5 text-xs text-zinc-400">
                {lang === 'zh' ? '示意动画 · 已加速' : 'Illustration · sped up'}
              </span>
              <button
                type="button"
                onClick={() => setPlaying((p) => !p)}
                className="font-mc inline-flex items-center gap-1 rounded-[2px] border-2 border-[#12151c] bg-[#464e5c] px-2.5 py-1 text-xs font-bold text-white shadow-[inset_1px_1px_0_rgba(255,255,255,0.28),inset_-1px_-1px_0_rgba(0,0,0,0.5)] hover:bg-[#555f70]"
              >
                {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                <span>{playing ? (lang === 'zh' ? '暂停' : 'Pause') : lang === 'zh' ? '播放' : 'Play'}</span>
              </button>
            </div>
          </div>

          {/* Tool Building 3-Phase Bar (MC Inventory Tabs) */}
          <div
            className="overflow-hidden border-b-2 border-[#12151c] bg-[#181c25]/90 transition-all duration-300"
            style={{
              maxHeight: mode === 'tool' ? 56 : 0,
              opacity: mode === 'tool' ? 1 : 0,
              borderBottomWidth: mode === 'tool' ? 2 : 0,
            }}
          >
            <div className="flex flex-wrap items-center justify-center gap-2 px-4 py-2.5 sm:gap-4">
              {[
                { key: 'write' as ToolPhase, zh: '① 编写程序', en: '① Write Script' },
                { key: 'run' as ToolPhase, zh: '② 执行程序', en: '② Execute Loop' },
                { key: 'inspect' as ToolPhase, zh: '③ 检查结果', en: '③ Inspect Result' },
              ].map((step) => {
                const active = toolPhase === step.key;
                return (
                  <span
                    key={step.key}
                    className={`font-mc rounded-[2px] border-2 px-3 py-0.5 text-xs font-bold transition ${
                      active
                        ? 'border-[#14532d] bg-[#1e3a29] text-emerald-300 shadow-[inset_1px_1px_0_rgba(255,255,255,0.18)]'
                        : 'border-transparent text-zinc-500'
                    }`}
                  >
                    {lang === 'zh' ? step.zh : step.en}
                  </span>
                );
              })}
            </div>
          </div>

          {/* Main 3-Zone Minecraft Diorama */}
          <div className="grid grid-cols-1 items-center gap-5 p-5 lg:grid-cols-12 lg:p-6">
            {/* LEFT ZONE: Pixel Steve + Recessed MC Keyboard & Mouse */}
            <div className="flex flex-col items-center gap-3.5 lg:col-span-3">
              {/* Classic recessed MC Player Inventory Slot housing Steve! */}
              <div className="flex w-full flex-col items-center rounded-[3px] border-2 border-[#11141b] bg-[#171b24] p-4 shadow-[inset_2px_2px_0_rgba(0,0,0,0.7),inset_-1px_-1px_0_rgba(255,255,255,0.12)]">
                <div className="font-mc mb-1 text-xs font-bold tracking-wider text-zinc-300">
                  {lang === 'zh' ? '智能体' : 'Agent'}
                </div>
                <PixelSteveAgent state={mode === 'direct' ? directBotState : toolBotState} />
                <div className="font-mono-tech mt-3 rounded-[2px] border border-[#2d3544] bg-[#0f131a] px-2.5 py-1 text-center text-xs text-zinc-200">
                  {botStatusText}
                </div>
              </div>

              {/* MC Beveled Keyboard & Mouse Slot */}
              <div className="w-full rounded-[3px] border-2 border-[#11141b] bg-[#171b24] p-3.5 shadow-[inset_2px_2px_0_rgba(0,0,0,0.7),inset_-1px_-1px_0_rgba(255,255,255,0.12)]">
                <McKeyboardMouse wDown={isWDown} lmbDown={isLmbDown} lang={lang} />
              </div>
            </div>

            {/* CENTER ZONE: Particle Streams (Direct) OR MC Command-Block / Book Editor (Tool) */}
            <div className="flex flex-col items-center justify-center lg:col-span-4">
              {mode === 'direct' ? (
                <div className="flex w-full flex-col items-center gap-5 rounded-[3px] border-2 border-[#11141b] bg-[#171b24] px-4 py-6 shadow-[inset_2px_2px_0_rgba(0,0,0,0.7),inset_-1px_-1px_0_rgba(255,255,255,0.12)]">
                  <ParticleStream
                    direction="left"
                    color="blue"
                    active={directBotState === 'observing'}
                    label={lang === 'zh' ? '画面与声音' : 'Screen & sound'}
                  />

                  <div className="rounded-[2px] border border-[#2c3442] bg-[#10141c] px-3 py-2.5 text-center text-xs leading-relaxed text-zinc-300">
                    {lang === 'zh'
                      ? '每挖一格，都要先看图、再想一想、最后按一下键。三小时，就这样一格一格地耗掉。'
                      : 'Every block means: look, think, press a key. Three hours drain away one block at a time.'}
                  </div>

                  <ParticleStream
                    direction="right"
                    color="gold"
                    active={directBotState === 'acting'}
                    label={lang === 'zh' ? '按 W + 左键' : 'W + left click'}
                  />
                </div>
              ) : (
                <div className="w-full overflow-hidden rounded-[3px] border-2 border-[#11141b] bg-[#12171e] shadow-[inset_2px_2px_0_rgba(0,0,0,0.75),inset_-1px_-1px_0_rgba(255,255,255,0.12)]">
                  <div className="flex items-center justify-between border-b-2 border-[#0d1016] bg-[#1f2632] px-3 py-2">
                    <div className="flex items-center gap-2">
                      <PixelIcon icon="book_and_quill" size={16} />
                      <span className="font-mono-tech text-xs font-bold text-emerald-200">
                        {lang === 'zh' ? '离线沙箱' : 'Offline Sandbox'} · mine.py
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => setShowRealScript(true)}
                      className="font-mono-tech text-xs font-semibold text-amber-300 underline decoration-amber-300/60 underline-offset-2 hover:text-amber-200"
                    >
                      {lang === 'zh' ? '看原始脚本' : 'See the real script'}
                    </button>
                  </div>

                  {/* Animated Pseudocode Lines */}
                  <div className="font-mono-tech min-h-[214px] space-y-0.5 p-3 text-xs leading-relaxed sm:text-xs">
                    {PSEUDO_LINES.slice(0, visibleCodeLines).map((line, idx) => {
                      const isCurrent = idx === activeCodeLine;
                      return (
                        <div
                          key={idx}
                          className={`flex items-center gap-2 rounded-[2px] px-2 py-0.5 transition-colors duration-100 ${
                            isCurrent
                              ? toolPhase === 'write'
                                ? 'bg-sky-500/25 text-sky-100 ring-1 ring-sky-400/50'
                                : 'bg-emerald-500/30 text-emerald-100 ring-1 ring-emerald-400/60'
                              : 'text-zinc-300'
                          }`}
                        >
                          <span className="w-4 select-none text-right text-xs text-zinc-600">
                            {idx + 1}
                          </span>
                          <span className="whitespace-pre">{line}</span>
                        </div>
                      );
                    })}
                  </div>

                  {/* Sandbox <-> Game live pixel particle lanes */}
                  <div className="flex flex-wrap items-center justify-around gap-2 border-t-2 border-[#0d1016] bg-[#1a202b] px-3 py-2.5">
                    <ParticleStream
                      direction="right"
                      color="gold"
                      active={toolDigging}
                      label={lang === 'zh' ? '自动按键' : 'Auto keys'}
                    />
                    <ParticleStream
                      direction="left"
                      color="blue"
                      active={toolReadingScreen || toolBrightened}
                      label={
                        toolBrightened
                          ? lang === 'zh'
                            ? '增亮截图'
                            : 'Brightened'
                          : lang === 'zh'
                            ? '读取画面'
                            : 'read_screen'
                      }
                    />
                  </div>
                </div>
              )}
            </div>

            {/* RIGHT ZONE: Authentic MC Beveled Game Viewport */}
            <div className="lg:col-span-5">
              <div className="relative overflow-hidden rounded-[3px] border-[3px] border-[#11141b] bg-black shadow-[inset_2px_2px_0_rgba(0,0,0,0.8),0_8px_24px_rgba(0,0,0,0.5)]">
                <div className="relative aspect-video w-full overflow-hidden">
                  <img
                    src={currentScreenSrc}
                    alt="Minecraft underground mining real gameplay frame"
                    className="h-full w-full object-cover transition-all duration-300"
                    style={{
                      filter: isRawDarkCave ? 'brightness(0.42) contrast(1.12)' : 'brightness(1.04)',
                    }}
                  />

                  {/* Top-left MC HUD label */}
                  <div className="font-mono-tech absolute left-2 top-2 flex items-center gap-1.5 rounded-[2px] border border-white/15 bg-black/78 px-2 py-0.5 text-xs text-zinc-200">
                    <span className="h-1.5 w-1.5 bg-emerald-400" />
                    {lang === 'zh' ? 'MC 实机矿洞 · Y = 15' : 'Vanilla Cave · Y = 15'}
                  </div>

                  {/* Blocks-mined counter: the visible payoff of each mode */}
                  <div
                    className={`absolute right-2 top-2 flex items-center gap-1.5 border-2 border-[#0b0d12] px-2 py-1 ${
                      isWDown ? 'bg-[#3b2f0c]/90' : 'bg-black/80'
                    }`}
                  >
                    <PixelIcon icon="stone_pickaxe" size={16} />
                    <span className="font-mc text-sm font-bold text-amber-300">
                      {lang === 'zh' ? `已挖 ${blocksMined} 格` : `${blocksMined} blocks`}
                    </span>
                  </div>

                  {/* Phase ③ Brightened Result MC Toast */}
                  {mode === 'tool' && toolBrightened && (
                    <div className="mc-toast absolute inset-x-3 bottom-3 flex items-center gap-2.5 rounded-[3px] px-3 py-2 text-xs text-emerald-200">
                      <PixelIcon icon="ender_eye" size={18} />
                      <span className="font-mc font-semibold">
                        {lang === 'zh'
                          ? '碰到矿了，脚本停下，把提亮后的截图交回给它'
                          : 'Ore found — the script stops and hands back a brightened screenshot'}
                      </span>
                    </div>
                  )}

                  {isRawDarkCave && (
                    <div className="font-mono-tech absolute bottom-2 left-2 rounded-[2px] bg-black/75 px-2 py-0.5 text-xs text-zinc-300">
                      {mode === 'direct'
                        ? lang === 'zh'
                          ? '没有火把，矿洞很黑'
                          : 'No torches — pitch dark'
                        : toolPhase === 'write'
                          ? lang === 'zh'
                            ? '写代码时，游戏不会暂停'
                            : 'The game keeps running while it codes'
                          : lang === 'zh'
                            ? '脚本每 0.18 秒看一次画面'
                            : 'Script checks the screen every 0.18s'}
                    </div>
                  )}
                </div>
              </div>

              <p className="mt-2.5 text-center text-sm text-zinc-400">
                {lang === 'zh'
                  ? '原型：GPT-6.3 Astra 在「冰桶挑战」里写的挖矿脚本'
                  : 'Based on the mining script GPT-6.3 Astra wrote during Ice Bucket Challenge.'}
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Portal Modal: View Authentic 18-Line GPT-6.3 Astra Script */}
      {showRealScript &&
        createPortal(
          <div
            className="fixed inset-0 z-[100] flex items-center justify-center bg-black/78 p-4 backdrop-blur-sm"
            onClick={() => setShowRealScript(false)}
          >
            <div
              className="w-full max-w-2xl overflow-hidden rounded-[4px] border-[3px] border-[#181c24] bg-[#141821] shadow-2xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between border-b-2 border-[#0d1016] bg-[#1f2632] px-4 py-3">
                <div className="flex items-center gap-2 font-mono-tech text-xs font-semibold text-emerald-300">
                  <PixelIcon icon="book_and_quill" size={16} />
                  <span>obsidian63_1228_r1 / agent_workspace / mine (GPT-6.3 Astra 实录原代码)</span>
                </div>
                <button
                  type="button"
                  aria-label="Close"
                  onClick={() => setShowRealScript(false)}
                  className="rounded p-1 text-zinc-400 hover:bg-white/10 hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <pre className="font-mono-tech max-h-[68vh] overflow-auto p-4 text-xs leading-relaxed text-zinc-200">
                {ASTRA_REAL_MINE_SCRIPT}
              </pre>
            </div>
          </div>,
          document.body,
        )}
    </section>
  );
};
