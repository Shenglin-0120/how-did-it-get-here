import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ADVANCEMENTS } from '../data/advancements';
import { AdvancementBadge, PixelIcon } from './PixelIcons';

interface Props {
  lang: 'en' | 'zh';
}

const FAVORITES = [
  'story/form_obsidian',
  'end/kill_dragon',
  'husbandry/tactical_fishing',
  'nether/return_to_sender',
  'story/smelt_iron',
  'adventure/spear_many_mobs',
  'husbandry/uh_oh',
  'nether/all_effects',
];

/**
 * Medium-size hero card: the only prompt an agent receives, with the advancement
 * name rolling through all 127. Click the card to spin to a random one.
 */
export const HeroPromptCard: React.FC<Props> = ({ lang }) => {
  const order = useMemo(() => {
    const fav = FAVORITES.map((id) => ADVANCEMENTS.findIndex((a) => a.id === id)).filter((i) => i >= 0);
    const rest = ADVANCEMENTS.map((_, i) => i).filter((i) => !fav.includes(i));
    for (let i = rest.length - 1; i > 0; i--) {
      const j = Math.floor(Math.abs(Math.sin(i * 12.9898) * 43758.5453) % (i + 1));
      [rest[i], rest[j]] = [rest[j], rest[i]];
    }
    return [...fav, ...rest];
  }, []);

  const [pos, setPos] = useState(0);
  const [paused, setPaused] = useState(false);
  const [spinning, setSpinning] = useState(false);
  const spinTimer = useRef<number | null>(null);

  useEffect(() => {
    if (paused || spinning) return;
    const id = window.setTimeout(() => setPos((p) => (p + 1) % order.length), 2800);
    return () => window.clearTimeout(id);
  }, [pos, paused, spinning, order.length]);

  useEffect(
    () => () => {
      if (spinTimer.current !== null) window.clearTimeout(spinTimer.current);
    },
    [],
  );

  const spin = () => {
    if (spinning) return;
    setSpinning(true);
    const delays = [50, 55, 60, 70, 85, 105, 130, 165, 210];
    let step = 0;
    const tickOnce = () => {
      setPos(Math.floor(Math.random() * order.length));
      step += 1;
      if (step < delays.length) spinTimer.current = window.setTimeout(tickOnce, delays[step]);
      else setSpinning(false);
    };
    spinTimer.current = window.setTimeout(tickOnce, delays[0]);
  };

  const adv = ADVANCEMENTS[order[pos]];
  const indexInAll = order[pos] + 1;

  return (
    <button
      type="button"
      onClick={spin}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      title={lang === 'zh' ? '点一下，随机换一个进度' : 'Click to spin another advancement'}
      className="bg-mc-panel group block w-full overflow-hidden text-left transition hover:brightness-110"
    >
      {/* Header */}
      <div className="flex items-center justify-between border-b-2 border-black/50 bg-black/30 px-4 py-1.5">
        <div className="flex items-center gap-2">
          <PixelIcon icon="book_and_quill" size={16} />
          <span className="font-mc text-sm text-zinc-300">
            {lang === 'zh' ? '它收到的唯一一句话' : 'The only thing it is told'}
          </span>
        </div>
        <span className="font-mc text-sm text-zinc-400">
          {indexInAll} / 127 · <span className="text-zinc-300 group-hover:text-white">{lang === 'zh' ? '点我换一个' : 'click to spin'}</span>
        </span>
      </div>

      {/* Prompt */}
      <div className="px-5 py-4">
        <div className="font-mc text-base text-zinc-300 sm:text-lg">
          <span className="text-[#55ff55]">&gt;</span> Complete the Minecraft advancement
        </div>
        <div className="mt-2 flex items-center gap-3">
          <div key={`b-${pos}`} className="mc-roll-in shrink-0">
            <AdvancementBadge icon={adv.icon} frame={adv.frame} state="unlocked" size={44} />
          </div>
          <div className="min-w-0 overflow-hidden">
            <div
              key={`t-${pos}`}
              className="mc-roll-in font-mc mc-shadow-sm break-words text-xl font-bold leading-tight text-[#ffff55] sm:truncate sm:text-3xl"
            >
              &ldquo;{adv.titleEn}&rdquo;.
              <span className="mc-cursor ml-1 inline-block w-2.5 bg-[#ffff55] align-middle sm:w-3" />
            </div>
          </div>
        </div>
      </div>

      {/* Footer */}
      <div className="flex flex-col gap-1.5 border-t-2 border-black/50 bg-black/25 px-5 py-2 sm:flex-row sm:items-center sm:justify-between">
        <div key={`d-${pos}`} className="mc-fade-in min-w-0 truncate text-sm">
          <span className="font-mc font-bold text-white">{lang === 'zh' ? adv.titleZh : adv.titleEn}</span>
          <span className="text-zinc-400">
            {' · '}
            {lang === 'zh' ? adv.descZh : adv.descEn}
          </span>
        </div>
        <div className="font-mc flex shrink-0 items-center gap-1.5 text-sm font-bold text-amber-300">
          <PixelIcon icon="clock" size={16} />
          {lang === 'zh' ? '限时 03:00:00' : 'Limit 03:00:00'}
        </div>
      </div>
    </button>
  );
};
