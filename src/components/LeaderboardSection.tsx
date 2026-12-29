import React from 'react';
import { Play } from 'lucide-react';
import {
  AGENT_SYSTEMS,
  BENCHMARK_RUNS,
  formatWallClock,
  type BenchmarkRun,
} from '../data/benchmarkRuns';
import { PixelIcon } from './PixelIcons';
import { SectionHeading } from './SectionHeading';

interface Props {
  lang: 'en' | 'zh';
  onOpenReplay: (run: BenchmarkRun) => void;
}

export const LeaderboardSection: React.FC<Props> = ({ lang, onOpenReplay }) => {
  return (
    <section id="leaderboard" className="relative py-20 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          lang={lang}
          icon="elytra"
          advZh="天空即为极限"
          advEn="Sky's the Limit"
          title={lang === 'en' ? 'Results' : '成绩'}
          desc={
            lang === 'en'
              ? 'Formal runs are on the way. For now, here is who is playing.'
              : '正式评测即将开跑。现在先看看，谁在玩。'
          }
        />

        {/* Player list, like the Tab overlay in multiplayer */}
        <div className="bg-mc-panel panel-lava mx-auto max-w-3xl p-3">
          <div className="font-mc mb-2 px-2 text-sm font-bold text-zinc-300">
            {lang === 'en' ? 'Players online' : '在线玩家'}
          </div>
          <div className="space-y-2">
            {AGENT_SYSTEMS.map((sys) => {
              const runs = BENCHMARK_RUNS.filter((r) => r.systemId === sys.id);
              const best = runs[0];
              return (
                <div key={sys.id} className="mc-slot flex items-center gap-3 px-3 py-2.5">
                  <img src={sys.logo} alt="" className="h-6 w-6 shrink-0 object-contain" />
                  <div className="min-w-0 flex-1">
                    <div className="font-mc text-base font-bold text-white">{sys.modelName}</div>
                    <div className="text-sm text-zinc-400">{sys.harnessName}</div>
                  </div>
                  {best ? (
                    <button
                      type="button"
                      onClick={() => onOpenReplay(best)}
                      className="mc-btn px-3 py-1.5 text-sm"
                    >
                      <PixelIcon icon={best.targetIcon} size={18} />
                      <span className="hidden sm:inline">
                        {lang === 'zh' ? best.targetTitleZh : best.targetTitleEn}
                      </span>
                      <span className="text-amber-200">{formatWallClock(best.elapsedS)}</span>
                      <Play className="h-3.5 w-3.5 fill-current" />
                    </button>
                  ) : (
                    <span className="font-mc text-sm text-zinc-300">
                      {lang === 'zh' ? '正在加入游戏……' : 'Joining the game…'}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        <p className="mc-shadow-sm mx-auto mt-5 max-w-3xl text-center text-base text-white/80">
          {lang === 'en'
            ? 'Later we will line agents up against human speedrunners from Speedrun.com and PaceMan.'
            : '之后还会请来 Speedrun.com 和 PaceMan 上的人类速通玩家，一起比一比。'}
        </p>
      </div>
    </section>
  );
};
