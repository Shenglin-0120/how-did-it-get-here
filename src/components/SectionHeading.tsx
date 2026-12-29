import React from 'react';
import { PixelIcon } from './PixelIcons';

interface Props {
  lang: 'en' | 'zh';
  icon: string;
  advZh: string;
  advEn: string;
  title: React.ReactNode;
  desc?: React.ReactNode;
  tone?: 'dark' | 'light';
  right?: React.ReactNode;
}

/**
 * Section heading whose eyebrow is a real vanilla advancement name rendered as an MC toast.
 */
export const SectionHeading: React.FC<Props> = ({
  lang,
  icon,
  advZh,
  advEn,
  title,
  desc,
  tone = 'dark',
  right,
}) => {
  const light = tone === 'light';
  return (
    <div className="mb-9 flex flex-col justify-between gap-5 lg:flex-row lg:items-end">
      <div className="max-w-2xl">
        <div className="mc-eyebrow">
          <PixelIcon icon={icon} size={22} />
          <span className="font-mc text-xs font-bold text-amber-300">
            {lang === 'zh' ? '进度' : 'Advancement'}
          </span>
          <span className="font-mc text-sm font-bold text-white">{lang === 'zh' ? advZh : advEn}</span>
        </div>
        <h2
          className={`mt-4 text-3xl font-bold tracking-tight sm:text-[42px] sm:leading-[1.15] ${
            light
              ? 'text-[#1b2433] drop-shadow-[0_2px_0_rgba(255,255,255,0.8)]'
              : 'mc-shadow-sm text-white'
          }`}
        >
          {title}
        </h2>
        {desc && (
          <p
            className={`mt-3.5 text-base leading-relaxed sm:text-lg ${
              light ? 'text-[#334155]' : 'mc-shadow-sm text-white/85'
            }`}
          >
            {desc}
          </p>
        )}
      </div>
      {right}
    </div>
  );
};
