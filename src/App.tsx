import React, { useEffect, useState } from 'react';
import {
  Github,
  ArrowRight,
  Copy,
  Check,
  Languages,
  Play,
  ExternalLink,
  Menu,
  X,
} from 'lucide-react';
import { AdvancementBadge, PixelIcon } from './components/PixelIcons';
import { BurstWord } from './components/BurstWord';
import { F3Overlay } from './components/F3Overlay';
import { HeroPromptCard } from './components/HeroPromptCard';
import { SectionHeading } from './components/SectionHeading';
import { AgentMechanismDemo } from './components/AgentMechanismDemo';
import { GameplayShowcase } from './components/GameplayShowcase';
import { ReplayModal } from './components/ReplayModal';
import { AdvancementExplorer } from './components/AdvancementExplorer';
import { EnvironmentRulesSection } from './components/EnvironmentRulesSection';
import { LeaderboardSection } from './components/LeaderboardSection';
import {
  BuildLimitUnderlay,
  CloudLayer,
  DepthRuler,
  StratumSeam,
  useBuildLimitOverscroll,
  useWorldDepth,
} from './components/WorldStrata';
import { BENCHMARK_RUNS, type BenchmarkRun } from './data/benchmarkRuns';
import { asset, assetUrl } from './lib/asset';

const HEADER_TINTS: Record<string, string> = {
  limit: 'rgba(20, 46, 108, 0.86)',
  sky: 'rgba(22, 54, 122, 0.82)',
  mountains: 'rgba(30, 47, 68, 0.86)',
  plains: 'rgba(35, 58, 28, 0.86)',
  lush: 'rgba(18, 38, 28, 0.88)',
  deep_dark: 'rgba(6, 25, 38, 0.9)',
  deepslate: 'rgba(38, 20, 18, 0.9)',
  bedrock: 'rgba(14, 16, 22, 0.92)',
};

const BIBTEX = `@misc{gethere2026,
  title  = {How Did It Get Here?: Evaluating Perception, Planning, Control, and Self-Built Tooling in Vanilla Minecraft},
  author = {Wang, Sheldon and Contributors},
  year   = {2026},
  url    = {https://howdiditgethere.ai}
}`;

const NAV_ITEMS = [
  { href: '#mechanism', zh: '怎么玩', en: 'How It Plays' },
  { href: '#showcase', zh: '实机回放', en: 'Replays' },
  { href: '#tree', zh: '127 项进度', en: 'Advancements' },
  { href: '#rules', zh: '游戏规则', en: 'Game Rules' },
  { href: '#leaderboard', zh: '成绩', en: 'Results' },
  { href: '#resources', zh: '论文与代码', en: 'Paper & Code' },
];

const SPLASH_ZH = ['限时三小时！', '127 道题！', '零攻略！', '会自己写脚本！', '也会死！', '只给一个进度名！'];
const SPLASH_EN = ['Three-hour clock!', '127 tests!', 'No walkthroughs!', 'Writes its own scripts!', 'It dies too!', 'One advancement name!'];

export function App() {
  const [splashIdx] = useState(() => Math.floor(Math.random() * SPLASH_ZH.length));
  const [lang, setLang] = useState<'en' | 'zh'>('zh');
  const [copied, setCopied] = useState(false);
  const [f3Open, setF3Open] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [activeReplay, setActiveReplay] = useState<BenchmarkRun | null>(null);

  const { pullPx, peekLimit, isRevealed } = useBuildLimitOverscroll();
  const depth = useWorldDepth(isRevealed);

  // Keyboard F3 toggle
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'F3') {
        e.preventDefault();
        setF3Open((v) => !v);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  // Support shareable hash URLs like #replay/gpt63-astra-obsidian-pilot
  useEffect(() => {
    const syncHash = () => {
      const hash = window.location.hash;
      if (hash.startsWith('#replay/')) {
        const id = hash.slice('#replay/'.length);
        const found = BENCHMARK_RUNS.find((r) => r.id === id) || null;
        setActiveReplay(found);
      }
    };
    syncHash();
    window.addEventListener('hashchange', syncHash);
    return () => window.removeEventListener('hashchange', syncHash);
  }, []);

  const handleOpenReplay = (run: BenchmarkRun) => {
    setActiveReplay(run);
    window.history.replaceState(null, '', `#replay/${run.id}`);
  };

  const handleCloseReplay = () => {
    setActiveReplay(null);
    if (window.location.hash.startsWith('#replay/')) {
      window.history.replaceState(null, '', window.location.pathname + window.location.search);
    }
  };

  const handleCopyBib = () => {
    navigator.clipboard?.writeText(BIBTEX);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="min-h-screen bg-[#162f6e] text-[#f3f4f8]">
      {/* Hidden Y=320 Build Limit layer sitting behind the top of the page */}
      <BuildLimitUnderlay lang={lang} pullPx={pullPx} />

      {/* Live Vanilla F3 Debug HUD (synced to live Y altitude & Biome) */}
      <F3Overlay enabled={f3Open} lang={lang} depth={depth} onClose={() => setF3Open(false)} />

      {/* Right-edge slim real-time Y Depth Ruler */}
      <DepthRuler depth={depth} lang={lang} onPeekLimit={peekLimit} />

      {/* Interactive MC Experience-Bar Replay Modal */}
      <ReplayModal run={activeReplay} lang={lang} onClose={handleCloseReplay} />

      {/* Entire page slides down smoothly ONLY when overscrolling upward at Y=319 */}
      <div
        className="relative z-10 min-h-screen"
        style={{
          transform: pullPx > 0 ? `translateY(${pullPx}px)` : undefined,
          transition:
            pullPx > 0
              ? 'transform 90ms ease-out'
              : 'transform 380ms cubic-bezier(0.22, 1, 0.36, 1)',
          boxShadow: pullPx > 0 ? '0 -14px 44px rgba(10, 22, 54, 0.65)' : undefined,
        }}
      >
        {/* Adaptive Frosted Sticky Top Bar */}
        <header
          className="sticky top-0 z-50 border-b border-white/15 backdrop-blur-md transition-colors duration-500"
          style={{ backgroundColor: HEADER_TINTS[depth.stratum.id] || HEADER_TINTS.sky }}
        >
          <div className="mx-auto flex h-15 max-w-6xl items-center justify-between px-4 sm:px-6 lg:px-8">
            <a href="#" className="group flex shrink-0 items-center gap-2.5">
              <AdvancementBadge icon="bucket" frame="challenge" state="unlocked" size={32} />
              <span className="font-mc mc-shadow-sm whitespace-nowrap text-sm font-bold tracking-wide text-white transition group-hover:text-sky-100 sm:text-base">
                {lang === 'en' ? 'How Did It Get Here?' : '为什么会变成这样呢？'}
              </span>
            </a>

            <nav className="hidden items-center gap-6 text-sm text-white/90 lg:flex">
              {NAV_ITEMS.map((item) => (
                <a key={item.href} href={item.href} className="font-mc transition hover:text-amber-200">
                  {lang === 'en' ? item.en : item.zh}
                </a>
              ))}
            </nav>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setF3Open((v) => !v)}
                className={`font-mono-tech rounded-[2px] border px-2.5 py-1 text-xs font-semibold transition ${
                  f3Open
                    ? 'border-white bg-white text-slate-950'
                    : 'border-white/25 bg-black/20 text-white hover:border-white/50'
                }`}
                title={lang === 'zh' ? '按键盘 F3 呼出原版调试屏' : 'Press F3 for Vanilla Debug HUD'}
              >
                F3
              </button>

              <button
                type="button"
                onClick={() => setLang((prev) => (prev === 'en' ? 'zh' : 'en'))}
                className="font-mono-tech inline-flex items-center gap-1.5 rounded-[2px] border border-white/25 bg-black/20 px-2.5 py-1 text-xs font-medium text-white transition hover:border-white/50"
              >
                <Languages className="h-3.5 w-3.5" />
                <span>{lang === 'en' ? '中文' : 'EN'}</span>
              </button>

              <a
                href="https://github.com/Shenglin-0120/how-did-it-get-here"
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 rounded-[2px] border border-white/25 bg-black/20 px-2.5 py-1 text-xs font-medium text-white transition hover:border-white/50"
              >
                <Github className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">GitHub</span>
              </a>

              {/* Mobile nav toggle */}
              <button
                type="button"
                onClick={() => setMobileNavOpen((v) => !v)}
                className="inline-flex items-center rounded-[2px] border border-white/25 bg-black/20 p-1.5 text-white lg:hidden"
                aria-label={lang === 'zh' ? '打开导航' : 'Toggle navigation'}
              >
                {mobileNavOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
              </button>
            </div>
          </div>

          {/* Mobile MC-styled dropdown menu */}
          {mobileNavOpen && (
            <div className="border-t border-white/10 px-4 pb-4 pt-3 lg:hidden">
              <div className="bg-mc-panel grid grid-cols-2 gap-2 p-2">
                {NAV_ITEMS.map((item) => (
                  <a
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileNavOpen(false)}
                    className="mc-btn text-sm"
                  >
                    {lang === 'en' ? item.en : item.zh}
                  </a>
                ))}
              </div>
            </div>
          )}
        </header>

        <main className="relative z-10">
          {/* ================= Y 256 · SKY: STREAMLINED HERO ================= */}
          <section
            id="hero"
            className="relative overflow-x-clip overflow-y-visible pb-16 pt-10 sm:pb-20 sm:pt-14"
            style={{
              background:
                'linear-gradient(180deg, #275ec7 0%, #4485e6 40%, #74b2f6 78%, #b6dafd 100%)',
            }}
          >
            <CloudLayer />

            <div className="relative mx-auto max-w-5xl px-4 sm:px-6 lg:px-8">
              <div className="flex flex-col items-center text-center">
                {/* Benchmark identity as a vanilla toast */}
                <div className="mc-eyebrow mb-6">
                  <PixelIcon icon="grass_block" size={22} />
                  <span className="font-mc text-sm font-bold text-white">
                    GetHere <span className="text-amber-300">·</span> Minecraft Agent Benchmark
                  </span>
                </div>

                {/* Monumental Bilingual Headline (It & Here bursts preserved) + MC splash text */}
                <div className="relative">
                <span aria-hidden="true" className="mc-splash pointer-events-none absolute -bottom-7 -right-6 hidden sm:block lg:-right-20">
                  {lang === 'en' ? SPLASH_EN[splashIdx] : SPLASH_ZH[splashIdx]}
                </span>
                <h1 className="mc-sky-shadow max-w-4xl text-balance text-4xl font-bold tracking-tight text-white sm:text-6xl lg:text-[72px] lg:leading-[1.1]">
                  {lang === 'en' ? (
                    <>
                      How Did{' '}
                      <BurstWord variant="ai" className="text-white">
                        It
                      </BurstWord>{' '}
                      Get{' '}
                      <BurstWord variant="mc" className="text-white">
                        Here
                      </BurstWord>
                      ?
                    </>
                  ) : (
                    <>
                      <span className="inline-block">为什么会变成</span>
                      <span className="inline-block">这样呢？</span>
                    </>
                  )}
                </h1>
                </div>

                {/* Companion English Interactive Title */}
                <div className="font-mc mc-shadow-sm mt-3 flex flex-wrap items-center justify-center gap-x-2 text-xl font-semibold tracking-wide text-white/95 sm:text-2xl">
                  {lang === 'zh' ? (
                    <>
                      <span>How Did</span>
                      <BurstWord variant="ai" compact className="font-semibold text-white">
                        It
                      </BurstWord>
                      <span>Get</span>
                      <BurstWord variant="mc" compact className="font-semibold text-white">
                        Here
                      </BurstWord>
                      <span>?</span>
                    </>
                  ) : (
                    <span className="text-base text-sky-50">为什么会变成这样呢？</span>
                  )}
                </div>

                {/* One-line hook that pays off the title */}
                <p className="font-mc mc-shadow-sm mt-7 max-w-3xl text-lg font-bold leading-relaxed text-white sm:text-2xl">
                  {lang === 'en' ? (
                    <>
                      <span className="inline-block">Give an AI one advancement name.</span>{' '}
                      <span className="inline-block">Come back three hours later and see how it got there.</span>
                    </>
                  ) : (
                    <>
                      <span className="inline-block">只告诉 AI 一个进度名，</span>
                      <span className="inline-block">三小时后回来看看，</span>
                      <span className="inline-block">它是怎么走到这一步的。</span>
                    </>
                  )}
                </p>

                {/* Small MC stone buttons: green primary + two gray */}
                <div className="mt-8 flex w-full flex-col items-stretch justify-center gap-3 sm:w-auto sm:flex-row sm:items-center">
                  <a href="#mechanism" className="mc-btn mc-btn-green">
                    {lang === 'en' ? 'How It Plays' : '看它怎么玩'}
                    <ArrowRight className="h-4 w-4" />
                  </a>
                  <a href="#showcase" className="mc-btn">
                    <Play className="h-3.5 w-3.5 fill-current" />
                    {lang === 'en' ? 'Watch Replays' : '看实机回放'}
                  </a>
                  <a href="#tree" className="mc-btn">
                    <PixelIcon icon="bucket" size={18} />
                    {lang === 'en' ? '127 Advancements' : '127 项进度'}
                  </a>
                </div>

                {/* Medium card: the one prompt, rolling through all 127 advancements */}
                <div className="mt-10 w-full max-w-2xl">
                  <HeroPromptCard lang={lang} />
                </div>
              </div>
            </div>
          </section>

          {/* SEAM: Daylight Sky -> Snow-Capped Jagged Peaks */}
          <StratumSeam
            bottomTexture="/mc-textures/strata/stone.png"
            topTint="#b6dafd"
            bottomTint="#dce7f2"
            bottomOpacity={0.36}
            accentBlockColor="#ffffff"
            accentSecondaryColor="#e0eefc"
            heightPx={88}
            seed={1}
          />

          {/* ================= Y 148 · SNOW PEAKS: DUAL-MODE MECHANISM DEMO ================= */}
          <div
            className="mc-stratum text-slate-900"
            style={{
              background: 'linear-gradient(180deg, #e4edf7 0%, #d0dde9 55%, #b9c8d7 100%)',
            }}
          >
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/stone.png'),
                opacity: 0.24,
                filter: 'brightness(1.18) contrast(0.95)',
              }}
            />
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/snow.png'),
                opacity: 0.56,
                maskImage: 'linear-gradient(180deg, black 0%, rgba(0,0,0,0.5) 40%, transparent 78%)',
                WebkitMaskImage:
                  'linear-gradient(180deg, black 0%, rgba(0,0,0,0.5) 40%, transparent 78%)',
              }}
            />
            <div className="relative z-10">
              <AgentMechanismDemo lang={lang} />
            </div>
          </div>

          {/* SEAM: Alpine Stone -> Sunlit Grass Lip & Rich Minecraft Earth */}
          <StratumSeam
            topTexture="/mc-textures/strata/stone.png"
            bottomTexture="/mc-textures/strata/dirt.png"
            topTint="#b9c8d7"
            bottomTint="#3c6e2c"
            topOpacity={0.28}
            bottomOpacity={0.55}
            accentBlockColor="#68b638"
            accentSecondaryColor="#488d25"
            heightPx={88}
            seed={2}
          />

          {/* ================= Y 64 · PLAINS SURFACE: GAMEPLAY SHOWCASE ================= */}
          <div
            className="mc-stratum"
            style={{
              background:
                'linear-gradient(180deg, #3c6e2c 0%, #2f5b25 18%, #4d3724 38%, #3f2c1d 100%)',
            }}
          >
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/dirt.png'),
                opacity: 0.44,
                maskImage: 'linear-gradient(180deg, transparent 10%, black 34%)',
                WebkitMaskImage: 'linear-gradient(180deg, transparent 10%, black 34%)',
              }}
            />
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/moss_block.png'),
                opacity: 0.42,
                maskImage: 'linear-gradient(180deg, black 0%, black 20%, transparent 40%)',
                WebkitMaskImage: 'linear-gradient(180deg, black 0%, black 20%, transparent 40%)',
              }}
            />
            <div className="relative z-10">
              <GameplayShowcase lang={lang} onOpenReplay={handleOpenReplay} />
            </div>
          </div>

          {/* SEAM: Plains Earth -> Mossy Lush Cave Ceiling */}
          <StratumSeam
            topTexture="/mc-textures/strata/dirt.png"
            bottomTexture="/mc-textures/strata/stone.png"
            topTint="#3f2c1d"
            bottomTint="#1c3325"
            topOpacity={0.44}
            bottomOpacity={0.55}
            accentBlockColor="#619437"
            accentSecondaryColor="#426b26"
            heightPx={84}
            seed={3}
          />

          {/* ================= Y 18 · LUSH CAVES: 127 ADVANCEMENTS ATLAS ================= */}
          <div
            className="mc-stratum"
            style={{
              background: 'linear-gradient(180deg, #1c3325 0%, #1d2e26 48%, #1d272b 100%)',
            }}
          >
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/tuff.png'),
                opacity: 0.34,
                filter: 'brightness(0.85) saturate(0.95)',
              }}
            />
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/moss_block.png'),
                opacity: 0.48,
                maskImage:
                  'linear-gradient(180deg, black 0%, rgba(0,0,0,0.45) 22%, transparent 45%)',
                WebkitMaskImage:
                  'linear-gradient(180deg, black 0%, rgba(0,0,0,0.45) 22%, transparent 45%)',
              }}
            />
            {/* Hanging Minecraft Glow-Berry Vines along cave ceiling */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-x-0 top-0 z-10 flex justify-around px-6 opacity-90"
            >
              {[1, 2, 1, 2, 1, 2].map((len, idx) => (
                <div key={idx} className="flex flex-col items-center">
                  {Array.from({ length: len }).map((_, j) => (
                    <img
                      key={j}
                      src={asset('/mc-textures/strata/cave_vines_lit.png')}
                      alt=""
                      width={44}
                      height={44}
                      className="pixel-crisp"
                      style={{
                        filter: 'drop-shadow(0 0 10px rgba(251, 191, 36, 0.55))',
                      }}
                    />
                  ))}
                </div>
              ))}
            </div>
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0"
              style={{
                background:
                  'radial-gradient(40% 28% at 20% 8%, rgba(251, 191, 36, 0.16), transparent 72%), radial-gradient(40% 28% at 80% 10%, rgba(251, 191, 36, 0.14), transparent 72%)',
              }}
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute left-4 top-36 hidden h-16 w-16 opacity-68 xl:block"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/iron_ore.png'),
                backgroundSize: '64px 64px',
                imageRendering: 'pixelated',
              }}
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute right-24 top-48 hidden h-16 w-16 opacity-65 xl:block"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/gold_ore.png'),
                backgroundSize: '64px 64px',
                imageRendering: 'pixelated',
              }}
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute bottom-28 left-8 hidden h-16 w-16 opacity-70 xl:block"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/lapis_ore.png'),
                backgroundSize: '64px 64px',
                imageRendering: 'pixelated',
              }}
            />
            <div className="relative z-10">
              <AdvancementExplorer lang={lang} onOpenReplay={handleOpenReplay} />
            </div>
          </div>

          {/* SEAM: Lush Caves -> Deep Dark Bioluminescent Sculk */}
          <StratumSeam
            topTexture="/mc-textures/strata/tuff.png"
            bottomTexture="/mc-textures/strata/sculk.png"
            topTint="#1d272b"
            bottomTint="#071f2d"
            topOpacity={0.34}
            bottomOpacity={0.82}
            accentBlockColor="#22d3ee"
            accentSecondaryColor="#0e7490"
            heightPx={88}
            seed={4}
          />

          {/* ================= Y -34 · DEEP DARK: ENVIRONMENT & RULES ================= */}
          <div
            className="mc-stratum"
            style={{
              background: 'linear-gradient(180deg, #071f2d 0%, #092636 48%, #071b29 100%)',
            }}
          >
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/deepslate.png'),
                opacity: 0.34,
                filter: 'brightness(0.95) contrast(1.05)',
              }}
            />
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/sculk.png'),
                opacity: 0.68,
                filter: 'brightness(1.18) saturate(1.25)',
                maskImage:
                  'radial-gradient(ellipse 46% 52% at 6% 24%, black 0%, transparent 74%), radial-gradient(ellipse 46% 52% at 94% 72%, black 0%, transparent 74%), linear-gradient(180deg, rgba(0,0,0,0.6) 0%, transparent 22%)',
                WebkitMaskImage:
                  'radial-gradient(ellipse 46% 52% at 6% 24%, black 0%, transparent 74%), radial-gradient(ellipse 46% 52% at 94% 72%, black 0%, transparent 74%), linear-gradient(180deg, rgba(0,0,0,0.6) 0%, transparent 22%)',
              }}
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0"
              style={{
                background:
                  'radial-gradient(48% 40% at 10% 25%, rgba(34, 211, 238, 0.16), transparent 72%), radial-gradient(48% 40% at 90% 76%, rgba(20, 184, 166, 0.16), transparent 72%)',
              }}
            />
            <div className="relative z-10">
              <EnvironmentRulesSection lang={lang} />
            </div>
          </div>

          {/* SEAM: Deep Dark Sculk -> Volcanic Diamond & Lava Deepslate */}
          <StratumSeam
            topTexture="/mc-textures/strata/sculk.png"
            bottomTexture="/mc-textures/deepslate_tiles.png"
            topTint="#071b29"
            bottomTint="#281718"
            topOpacity={0.55}
            bottomOpacity={0.68}
            accentBlockColor="#f97316"
            accentSecondaryColor="#b45309"
            heightPx={84}
            seed={5}
          />

          {/* ================= Y -56 · DEEPSLATE & LAVA: RESULTS & HUMAN REFERENCE ================= */}
          <div
            className="mc-stratum"
            style={{
              background: 'linear-gradient(180deg, #24161a 0%, #311916 58%, #471e12 100%)',
            }}
          >
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/deepslate_tiles.png'),
                opacity: 0.36,
                filter: 'brightness(0.95) contrast(1.1)',
              }}
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute left-6 top-24 hidden h-16 w-16 opacity-78 xl:block"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/deepslate_diamond_ore.png'),
                backgroundSize: '64px 64px',
                imageRendering: 'pixelated',
                filter: 'drop-shadow(0 0 12px rgba(34, 211, 238, 0.45))',
              }}
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute right-24 top-32 hidden h-16 w-16 opacity-75 xl:block"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/deepslate_redstone_ore.png'),
                backgroundSize: '64px 64px',
                imageRendering: 'pixelated',
                filter: 'drop-shadow(0 0 12px rgba(239, 68, 68, 0.45))',
              }}
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-x-0 bottom-0 h-44"
              style={{
                background:
                  'linear-gradient(0deg, rgba(249, 115, 22, 0.32) 0%, rgba(234, 88, 12, 0.14) 45%, transparent 100%)',
              }}
            />
            <div
              aria-hidden="true"
              className="mc-stratum-tex"
              style={{
                top: 'auto',
                height: '32px',
                backgroundImage: assetUrl('/mc-textures/strata/lava_still.png'),
                opacity: 0.52,
                maskImage: 'linear-gradient(0deg, black 0%, transparent 100%)',
                WebkitMaskImage: 'linear-gradient(0deg, black 0%, transparent 100%)',
              }}
            />
            <div className="relative z-10">
              <LeaderboardSection lang={lang} onOpenReplay={handleOpenReplay} />
            </div>
          </div>

          {/* SEAM: Volcanic Lava -> Indestructible Bedrock Floor (Y = -64) */}
          <StratumSeam
            topTexture="/mc-textures/strata/lava_still.png"
            bottomTexture="/mc-textures/strata/bedrock.png"
            topTint="#471e12"
            bottomTint="#181a22"
            topOpacity={0.55}
            bottomOpacity={0.86}
            heightPx={80}
            seed={6}
          />

          {/* ================= Y -64 · BEDROCK: RESEARCH & RESOURCES ================= */}
          <div
            className="mc-stratum"
            style={{
              background: 'linear-gradient(180deg, #181a22 0%, #101218 100%)',
            }}
          >
            <div
              className="mc-stratum-tex"
              style={{
                backgroundImage: assetUrl('/mc-textures/strata/bedrock.png'),
                opacity: 0.42,
                filter: 'brightness(0.85) contrast(1.15)',
              }}
            />

            <section id="resources" className="relative z-10 py-20 sm:py-24">
              <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
                <SectionHeading
                  lang={lang}
                  icon="end_stone"
                  advZh="结束了？"
                  advEn="The End?"
                  title={lang === 'en' ? 'Paper, Code & Data' : '论文、代码与数据'}
                  desc={
                    lang === 'en'
                      ? 'Our first paper studies a subset of tasks. This page keeps tracking all 127.'
                      : '第一篇论文研究了其中一部分任务，这个主页会一直跟进全部 127 项。'
                  }
                />

                {/* Resource item slots (unreleased ones are honest placeholders, not fake links) */}
                <div className="mb-8 grid grid-cols-2 gap-3 lg:grid-cols-4">
                  {[
                    {
                      icon: 'enchanted_book',
                      titleEn: 'Paper',
                      titleZh: '论文',
                      subEn: 'ICML · coming soon',
                      subZh: 'ICML · 即将发布',
                      href: null as string | null,
                    },
                    {
                      icon: 'crafter',
                      titleEn: 'GitHub',
                      titleZh: 'GitHub',
                      subEn: 'Harness & judge',
                      subZh: '评测框架与裁判',
                      href: 'https://github.com/Shenglin-0120/how-did-it-get-here',
                    },
                    {
                      icon: 'chiseled_bookshelf',
                      titleEn: 'Benchmark Spec',
                      titleZh: '评测规范',
                      subEn: 'Coming soon',
                      subZh: '即将发布',
                      href: null,
                    },
                    {
                      icon: 'map',
                      titleEn: 'Runs & Traces',
                      titleZh: '实验数据与轨迹',
                      subEn: 'Coming soon',
                      subZh: '即将发布',
                      href: null,
                    },
                  ].map((res) => {
                    const inner = (
                      <>
                        <div className="mc-slot flex h-14 w-14 shrink-0 items-center justify-center">
                          <PixelIcon icon={res.icon} size={34} />
                        </div>
                        <div className="min-w-0">
                          <div className="font-mc text-base font-bold text-white">
                            {lang === 'en' ? res.titleEn : res.titleZh}
                          </div>
                          <div className={`mt-0.5 text-sm ${res.href ? 'text-emerald-300' : 'text-zinc-400'}`}>
                            {lang === 'en' ? res.subEn : res.subZh}
                            {res.href && <ExternalLink className="ml-1 inline h-3.5 w-3.5" />}
                          </div>
                        </div>
                      </>
                    );
                    return res.href ? (
                      <a
                        key={res.titleEn}
                        href={res.href}
                        target="_blank"
                        rel="noreferrer"
                        className="bg-mc-panel flex items-center gap-3.5 p-3.5 transition hover:brightness-125"
                      >
                        {inner}
                      </a>
                    ) : (
                      <div key={res.titleEn} className="bg-mc-panel flex items-center gap-3.5 p-3.5 opacity-80">
                        {inner}
                      </div>
                    );
                  })}
                </div>

                {/* BibTeX Block */}
                <div className="bg-mc-panel p-5 sm:p-6">
                  <div className="mb-3 flex items-center justify-between">
                    <span className="font-mc text-sm font-bold text-zinc-200">BibTeX</span>
                    <button type="button" onClick={handleCopyBib} className="mc-btn px-3 py-1.5 text-sm">
                      {copied ? (
                        <>
                          <Check className="h-3.5 w-3.5" />
                          {lang === 'en' ? 'Copied' : '已复制'}
                        </>
                      ) : (
                        <>
                          <Copy className="h-3.5 w-3.5" />
                          {lang === 'en' ? 'Copy' : '复制'}
                        </>
                      )}
                    </button>
                  </div>
                  <pre className="mc-slot overflow-x-auto p-4 text-xs leading-relaxed text-zinc-200">
                    {BIBTEX}
                  </pre>
                </div>
              </div>
            </section>

            {/* Below bedrock: the Void ending */}
            <footer className="relative z-10 overflow-hidden">
              <div className="h-24 bg-gradient-to-b from-transparent to-black" />
              <div className="bg-black px-4 pb-14 pt-6 text-center">
                <p className="font-mc text-base text-white sm:text-lg">
                  {lang === 'en' ? 'GetHereAgent fell out of the world' : 'GetHereAgent 掉出了这个世界'}
                </p>
                <p className="mt-2 text-sm text-zinc-500">
                  {lang === 'en'
                    ? 'Independent academic benchmark · Not affiliated with Mojang or Microsoft'
                    : '独立学术评测项目 · 与 Mojang / Microsoft 无关'}
                </p>
                <a href="#" className="mc-btn mt-6">
                  {lang === 'en' ? 'Respawn' : '重生'}
                </a>
              </div>
            </footer>
          </div>
        </main>
      </div>
    </div>
  );
}

export default App;
