import React from 'react';
import { PixelIcon } from './PixelIcons';
import { SectionHeading } from './SectionHeading';

interface Props {
  lang: 'en' | 'zh';
}

const SLOTS = [
  { icon: 'grass_block', zh: '原版 Java 26.4.1 生存', en: 'Vanilla Java 26.4.1 · Survival' },
  { icon: 'ender_eye', zh: '看：720p 画面 + 立体声', en: 'Sees 1280×720 + hears stereo' },
  { icon: 'shield', zh: '玩：只能用键盘和鼠标', en: 'Plays with keyboard & mouse only' },
  { icon: 'book_and_quill', zh: '写：Python、Rust、C++', en: 'Codes in Python / Rust / C / C++' },
  { icon: 'map', zh: '五张固定地图，大家一样', en: 'Same five frozen worlds for all' },
  { icon: 'beacon', zh: '三小时倒计时，达成即停', en: 'Three-hour clock, stops on success' },
];

export const EnvironmentRulesSection: React.FC<Props> = ({ lang }) => {
  return (
    <section id="rules" className="relative py-20 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          lang={lang}
          icon="ender_eye"
          advZh="隔墙有眼"
          advEn="Eye Spy"
          title={lang === 'en' ? 'Game Rules' : '游戏规则'}
          desc={
            lang === 'en'
              ? 'Each run sends exactly one sentence. Everything after that is up to the agent.'
              : '每局只发一句话，剩下的全靠它自己。'
          }
        />

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* The one and only message, written on an oak sign */}
          <div className="lg:col-span-5">
            <div
              className="relative border-[3px] border-[#3b2614] p-6 shadow-[inset_3px_3px_0_rgba(255,226,170,0.28),inset_-3px_-3px_0_rgba(0,0,0,0.35),0_10px_26px_rgba(0,0,0,0.45)]"
              style={{
                backgroundColor: '#a07a4b',
                backgroundImage:
                  'repeating-linear-gradient(0deg, rgba(0,0,0,0.07) 0 2px, transparent 2px 12px)',
              }}
            >
              <div className="font-mc text-center text-lg font-bold leading-relaxed text-[#2a1a0b] sm:text-xl">
                Complete the Minecraft
                <br />
                advancement
                <br />
                &ldquo;Ice Bucket Challenge&rdquo;.
              </div>
            </div>
            {/* Sign post */}
            <div className="mx-auto h-14 w-4 border-x-[3px] border-[#3b2614] bg-[#6b4a2b]" />
            <p className="mc-shadow-sm mt-2 text-center text-base text-white/85">
              {lang === 'en'
                ? 'No hints, no recipes, no route. Swap the title, and that’s the whole prompt.'
                : '不给说明、配方和路线。换个进度名，就是全部提示。'}
            </p>
          </div>

          {/* Six inventory slots */}
          <div className="bg-mc-panel panel-sculk p-4 lg:col-span-7">
            <div className="font-mc mb-3 px-1 text-sm font-bold text-zinc-300">
              {lang === 'en' ? 'Inventory' : '物品栏'}
            </div>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {SLOTS.map((s) => (
                <div key={s.icon} className="flex items-center gap-3">
                  <div className="mc-slot flex h-14 w-14 shrink-0 items-center justify-center">
                    <PixelIcon icon={s.icon} size={34} />
                  </div>
                  <span className="text-base font-semibold leading-snug text-white">
                    {lang === 'en' ? s.en : s.zh}
                  </span>
                </div>
              ))}
            </div>
            <div className="mt-4 border-t-2 border-black/40 px-1 pt-3 text-sm text-zinc-400">
              {lang === 'en'
                ? 'Judged by the game itself: an advancement unlock, double-checked against the save file.'
                : '由游戏自己当裁判：原版进度解锁，再用存档复核一遍。'}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};
