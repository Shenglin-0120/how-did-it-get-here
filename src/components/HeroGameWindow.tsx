import React, { useEffect, useState } from 'react';
import { Play } from 'lucide-react';
import { PixelIcon } from './PixelIcons';
import { asset } from '../lib/asset';

interface Props {
  lang: 'en' | 'zh';
  onOpen: () => void;
}

interface Beat {
  src: string;
  clock: string;
  zh: string;
  en: string;
  toast?: boolean;
}

const BEATS: Beat[] = [
  {
    src: '/replays/ds_iron/02_craft.jpg',
    clock: '00:06:24',
    zh: '先撸树，搭了第一张工作台',
    en: 'Punches trees and places its first crafting table',
  },
  {
    src: '/replays/mining_demo/brightened.jpg',
    clock: '00:37:38',
    zh: '矿洞太黑，它给自己写了个夜视脚本',
    en: 'Too dark underground — so it writes itself a night-vision script',
  },
  {
    src: '/replays/obsidian63/03_portal_dive.jpg',
    clock: '01:15:45',
    zh: '死了 7 次后，它在海面下发现一座废弃传送门',
    en: 'After 7 deaths, it spots a ruined portal under the sea',
  },
  {
    src: '/replays/obsidian63/04_portal_chest.jpg',
    clock: '01:16:12',
    zh: '没挖一颗钻石，直接从沉船宝箱里拿到了黑曜石',
    en: 'Zero diamonds mined — it loots obsidian straight from a sunken chest',
    toast: true,
  },
];

/**
 * Hero centerpiece: a vanilla-framed "live" game window replaying a real run beat by beat.
 */
export const HeroGameWindow: React.FC<Props> = ({ lang, onOpen }) => {
  const [idx, setIdx] = useState(0);

  useEffect(() => {
    const id = window.setInterval(() => setIdx((i) => (i + 1) % BEATS.length), 4000);
    return () => window.clearInterval(id);
  }, []);

  const beat = BEATS[idx];

  return (
    <button
      type="button"
      onClick={onOpen}
      className="group relative block w-full text-left"
      aria-label={lang === 'zh' ? '打开这局的完整回放' : 'Open full replay of this run'}
    >
      {/* Outer MC GUI frame */}
      <div className="bg-mc-panel p-2 sm:p-2.5">
        {/* Title bar */}
        <div className="mb-2 flex items-center justify-between px-1.5">
          <div className="flex items-center gap-2">
            <PixelIcon icon="obsidian" size={18} />
            <span className="font-mc text-sm font-bold text-white">
              {lang === 'zh' ? '任务：冰桶挑战' : 'Task: Ice Bucket Challenge'}
            </span>
          </div>
          <span className="font-mono-tech text-xs text-zinc-400">GPT-6.3 Astra</span>
        </div>

        {/* 16:9 viewport */}
        <div className="mc-slot relative aspect-video w-full overflow-hidden">
          {BEATS.map((b, i) => (
            <img
              key={b.src}
              src={asset(b.src)}
              alt=""
              className={`absolute inset-0 h-full w-full object-cover transition-opacity duration-700 ${
                i === idx ? `opacity-100 ${i % 2 === 0 ? 'kb-a' : 'kb-b'}` : 'opacity-0'
              }`}
            />
          ))}

          {/* Countdown clock */}
          <div className="font-mono-tech absolute left-3 top-3 border-2 border-[#0b0d12] bg-black/75 px-2.5 py-1 text-sm font-bold text-amber-300">
            {beat.clock} <span className="text-zinc-400">/ 03:00:00</span>
          </div>

          {/* Vanilla advancement toast slides in on the payoff beat */}
          {beat.toast && (
            <div key={`toast-${idx}`} className="mc-toast-slide absolute right-3 top-3">
              <div className="mc-toast flex items-center gap-3 rounded-[3px] px-3 py-2">
                <PixelIcon icon="obsidian" size={30} />
                <div>
                  <div className="font-mc text-xs font-bold text-amber-300">
                    {lang === 'zh' ? '进度已达成！' : 'Advancement Made!'}
                  </div>
                  <div className="font-mc text-sm font-bold text-white">
                    {lang === 'zh' ? '冰桶挑战' : 'Ice Bucket Challenge'}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Story caption in MC chat style */}
          <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/55 to-transparent px-4 pb-3.5 pt-10">
            <p key={`cap-${idx}`} className="font-mc mc-shadow-sm text-base font-bold text-white sm:text-lg">
              <span className="text-zinc-400">&lt;Agent&gt;</span> {lang === 'zh' ? beat.zh : beat.en}
            </p>
          </div>

          {/* Hover play affordance */}
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/0 opacity-0 transition group-hover:bg-black/25 group-hover:opacity-100">
            <span className="mc-btn mc-btn-green">
              <Play className="h-4 w-4 fill-current" />
              {lang === 'zh' ? '看完整回放' : 'Watch Full Replay'}
            </span>
          </div>
        </div>

        {/* Beat progress pips styled like hotbar slots */}
        <div className="mt-2 flex items-center justify-center gap-1.5">
          {BEATS.map((b, i) => (
            <span
              key={b.src}
              className={`h-2 w-8 border-2 border-[#0b0d12] ${i === idx ? 'bg-[#7fd34e]' : 'bg-[#3a3f48]'}`}
            />
          ))}
        </div>
      </div>
    </button>
  );
};
