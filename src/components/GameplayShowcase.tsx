import React, { useEffect, useRef, useState } from 'react';
import { Play } from 'lucide-react';
import {
  BENCHMARK_RUNS,
  formatWallClock,
  getSystemMeta,
  type BenchmarkRun,
} from '../data/benchmarkRuns';
import { AdvancementBadge, PixelIcon } from './PixelIcons';
import { SectionHeading } from './SectionHeading';
import { HeroGameWindow } from './HeroGameWindow';

interface Props {
  lang: 'en' | 'zh';
  onOpenReplay: (run: BenchmarkRun) => void;
}

const ShowcaseCard: React.FC<{
  run: BenchmarkRun;
  lang: 'en' | 'zh';
  onOpen: () => void;
}> = ({ run, lang, onOpen }) => {
  const cardRef = useRef<HTMLButtonElement | null>(null);
  const [inView, setInView] = useState(false);
  const [frameIdx, setFrameIdx] = useState(0);

  useEffect(() => {
    const el = cardRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') {
      setInView(true);
      return;
    }
    const io = new IntersectionObserver((entries) => setInView(entries[0]?.isIntersecting ?? false), {
      threshold: 0.2,
    });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  const frames = run.media.kind === 'frames' ? run.media.frames : [];

  useEffect(() => {
    if (!inView || frames.length <= 1) return;
    const id = window.setInterval(() => setFrameIdx((i) => (i + 1) % frames.length), 3800);
    return () => window.clearInterval(id);
  }, [inView, frames.length]);

  const sys = getSystemMeta(run.systemId);

  return (
    <button
      ref={cardRef}
      type="button"
      onClick={onOpen}
      className="bg-mc-panel group flex flex-col p-2 text-left transition hover:-translate-y-1"
    >
      {/* Live-feeling viewport */}
      <div className="mc-slot relative aspect-video w-full overflow-hidden">
        {frames.map((f, i) => (
          <img
            key={f.src}
            src={f.src}
            alt=""
            className={`absolute inset-0 h-full w-full object-cover transition-opacity duration-700 ${
              i === frameIdx ? `opacity-100 ${i % 2 === 0 ? 'kb-a' : 'kb-b'}` : 'opacity-0'
            }`}
          />
        ))}

        <div className="mc-toast absolute left-2 top-2 flex items-center gap-2 rounded-[3px] px-2 py-1">
          <PixelIcon icon={run.targetIcon} size={20} />
          <span className="font-mc text-sm font-bold text-white">
            {lang === 'zh' ? run.targetTitleZh : run.targetTitleEn}
          </span>
        </div>

        <div className="font-mono-tech absolute right-2 top-2 border-2 border-[#0b0d12] bg-black/75 px-2 py-0.5 text-sm font-bold text-amber-300">
          {formatWallClock(run.elapsedS)}
        </div>

        <div className="pointer-events-none absolute inset-0 flex items-center justify-center opacity-0 transition group-hover:bg-black/25 group-hover:opacity-100">
          <span className="mc-btn mc-btn-green">
            <Play className="h-4 w-4 fill-current" />
            {lang === 'zh' ? '看回放' : 'Replay'}
          </span>
        </div>
      </div>

      {/* Headline does the talking */}
      <div className="flex flex-1 flex-col justify-between px-2 pb-1.5 pt-3.5">
        <h3 className="font-mc mc-shadow-sm text-lg font-bold leading-snug text-white sm:text-xl">
          {lang === 'zh' ? run.headlineZh : run.headlineEn}
        </h3>
        <div className="mt-3 flex items-center gap-2 text-sm text-zinc-400">
          <img src={sys.logo} alt="" className="h-4 w-4 object-contain" />
          <span className="text-zinc-200">{sys.modelName}</span>
          <span>·</span>
          <span>{lang === 'zh' ? `死亡 ${run.deaths} 次` : `${run.deaths} deaths`}</span>
        </div>
      </div>
    </button>
  );
};

export const GameplayShowcase: React.FC<Props> = ({ lang, onOpenReplay }) => {
  const featuredRuns = BENCHMARK_RUNS.filter((r) => r.featured);
  const spotlightRun = featuredRuns.find((r) => r.id === 'gpt63-astra-obsidian-pilot');
  const sideRuns = featuredRuns.filter((r) => r.id !== spotlightRun?.id);

  return (
    <section id="showcase" className="relative py-20 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          lang={lang}
          icon="netherite_boots"
          advZh="热门景点"
          advEn="Hot Tourist Destinations"
          title={lang === 'en' ? 'How Did They Get There?' : '它们是怎么走到这一步的'}
          desc={
            lang === 'en'
              ? 'Handed nothing but an advancement name, what would an AI do? Open any run and drag the XP bar to watch it all.'
              : '只拿到一个进度名的 AI，会做出哪些你想不到的决定？点开任意一局，拖动经验条看完整过程。'
          }
        />

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Spotlight: one run told beat by beat */}
          {spotlightRun && (
            <div className="lg:col-span-8">
              <HeroGameWindow lang={lang} onOpen={() => onOpenReplay(spotlightRun)} />
            </div>
          )}

          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:col-span-4 lg:grid-cols-1">
          {sideRuns.map((run) => (
            <ShowcaseCard key={run.id} run={run} lang={lang} onOpen={() => onOpenReplay(run)} />
          ))}

          {/* Next run teaser */}
          <div className="bg-mc-panel flex flex-col p-2">
            <div className="mc-slot flex aspect-video w-full flex-col items-center justify-center gap-3">
              <div className="flex items-center gap-2.5">
                <AdvancementBadge icon="lava_bucket" frame="task" state="locked" size={44} />
                <AdvancementBadge icon="pufferfish_bucket" frame="task" state="locked" size={44} />
                <AdvancementBadge icon="dragon_head" frame="task" state="locked" size={44} />
              </div>
              <span className="font-mc text-sm text-zinc-400">{lang === 'zh' ? '正在录制中……' : 'Recording…'}</span>
            </div>
            <div className="flex flex-1 flex-col justify-between px-2 pb-1.5 pt-3.5">
              <h3 className="font-mc mc-shadow-sm text-lg font-bold leading-snug text-white sm:text-xl">
                {lang === 'zh' ? '下一局，它又会怎么走到那一步？' : 'How will the next one get there?'}
              </h3>
              <div className="mt-3 text-sm text-zinc-400">
                {lang === 'zh' ? '热腾腾的 · 战术性钓鱼 · 解放末地' : 'Hot Stuff · Tactical Fishing · Free the End'}
              </div>
            </div>
          </div>
          </div>
        </div>
      </div>
    </section>
  );
};
