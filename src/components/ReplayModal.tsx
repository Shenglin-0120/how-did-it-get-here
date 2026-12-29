import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Code2, Filter, Pause, Play, SkipBack, SkipForward, X } from 'lucide-react';
import {
  formatWallClock,
  getSystemMeta,
  type BenchmarkRun,
  type ReplayEvent,
} from '../data/benchmarkRuns';
import { AdvancementBadge, PixelIcon } from './PixelIcons';

interface ReplayModalProps {
  run: BenchmarkRun | null;
  lang: 'en' | 'zh';
  onClose: () => void;
}

/**
 * Authentic Minecraft Pixel Half-Heart icon for near-death events on the XP timeline.
 */
const PixelHalfHeart: React.FC<{ size?: number }> = ({ size = 18 }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 9 9"
    shapeRendering="crispEdges"
    className="pixel-crisp shrink-0"
  >
    {/* Outer black border */}
    <path
      d="M1 1h2v1h1v1h1V2h1V1h2v1h1v3H8v1H7v1H6v1H5v1H4V8H3V7H2V6H1V5H0V2h1V1z"
      fill="#111111"
    />
    {/* Empty right half */}
    <path d="M5 3h1V2h2v3H7v1H6v1H5V3z" fill="#2c2428" />
    {/* Filled bright red left half + pixel shine */}
    <path d="M1 2h2v1h1v4H3V6H2V5H1V2z" fill="#ef4444" />
    <rect x="2" y="3" width="1" height="1" fill="#fca5a5" />
  </svg>
);

const EventMarkerIcon: React.FC<{ ev: ReplayEvent; size?: number }> = ({ ev, size = 18 }) => {
  if (ev.kind === 'near_death') return <PixelHalfHeart size={size} />;
  if (ev.kind === 'death') return <PixelIcon icon="skeleton_skull" size={size} />;
  if (ev.kind === 'code') return <PixelIcon icon="book_and_quill" size={size} />;
  if (ev.kind === 'craft') return <PixelIcon icon={ev.icon || 'crafting_table'} size={size} />;
  if (ev.kind === 'advancement') {
    return <PixelIcon icon={ev.icon || 'iron_ingot'} size={size} />;
  }
  return <PixelIcon icon={ev.icon || 'wooden_pickaxe'} size={size} />;
};

const SPEEDS = [1, 2, 4, 8];

/**
 * Spreads closely spaced timeline event icons cleanly within [2.5%, 97.5%] so two
 * near-coincident milestones (e.g. 01:15:45 & 01:16:12) never overlap or clip!
 */
function spreadMarkerPositions(
  events: ReplayEvent[],
  totalS: number,
  minGapPct = 4.2,
): Array<{ ev: ReplayEvent; leftPct: number }> {
  const sorted = [...events]
    .sort((a, b) => a.timeS - b.timeS)
    .map((ev) => ({
      ev,
      leftPct: Math.max(2.5, Math.min(97.5, (ev.timeS / Math.max(1, totalS)) * 100)),
    }));

  // Forward pass: push overlapping neighbors right
  for (let i = 1; i < sorted.length; i++) {
    if (sorted[i].leftPct - sorted[i - 1].leftPct < minGapPct) {
      sorted[i].leftPct = sorted[i - 1].leftPct + minGapPct;
    }
  }
  // Backward pass if last item exceeded 97.5%
  if (sorted.length > 0 && sorted[sorted.length - 1].leftPct > 97.5) {
    sorted[sorted.length - 1].leftPct = 97.5;
    for (let i = sorted.length - 2; i >= 0; i--) {
      if (sorted[i + 1].leftPct - sorted[i].leftPct < minGapPct) {
        sorted[i].leftPct = Math.max(2.5, sorted[i + 1].leftPct - minGapPct);
      }
    }
  }
  return sorted;
}

export const ReplayModal: React.FC<ReplayModalProps> = ({ run, lang, onClose }) => {
  const [currentS, setCurrentS] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState(4);
  const [highlightsOnly, setHighlightsOnly] = useState(false);
  const [hoveredEventId, setHoveredEventId] = useState<string | null>(null);
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  const barRef = useRef<HTMLDivElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  // Reset state whenever a new run opens
  useEffect(() => {
    if (!run) return;
    setCurrentS(0);
    setPlaying(true);
    setHighlightsOnly(false);
    setSelectedEventId(run.events[0]?.id ?? null);
  }, [run]);

  // Close on Escape
  useEffect(() => {
    if (!run) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [run, onClose]);

  const visibleEvents = useMemo(() => {
    if (!run) return [];
    return highlightsOnly ? run.events.filter((e) => e.highlight) : run.events;
  }, [run, highlightsOnly]);

  // Advance playback timer for frame-sequence replays
  useEffect(() => {
    if (!run || !playing || dragging) return;
    if (run.media.kind === 'video') {
      if (videoRef.current) {
        videoRef.current.playbackRate = speed;
        videoRef.current.play().catch(() => {});
      }
      return;
    }
    // Frame-sequence timeline advances smoothly across the 1–2h run (scaled so a full run traverses in ~28s at 1x)
    const stepPerTick = Math.max(8, (run.elapsedS / 140) * (speed / 2));
    const timer = window.setInterval(() => {
      setCurrentS((prev) => {
        const next = prev + stepPerTick;
        return next >= run.elapsedS ? 0 : next;
      });
    }, 200);
    return () => window.clearInterval(timer);
  }, [run, playing, speed, dragging]);

  if (!run) return null;

  const sys = getSystemMeta(run.systemId);
  const pct = Math.max(0, Math.min(100, (currentS / Math.max(1, run.elapsedS)) * 100));

  // Resolve active frame (for frame-sequence replays)
  const activeFrame = (() => {
    if (run.media.kind !== 'frames') return null;
    const frames = run.media.frames;
    let chosen = frames[0];
    for (const f of frames) {
      if (currentS >= f.timeS) chosen = f;
    }
    return chosen;
  })();

  // Resolve closest active event near currentS (or explicitly clicked event)
  const activeEvent = (() => {
    if (selectedEventId) {
      const explicit = run.events.find((e) => e.id === selectedEventId);
      if (explicit && Math.abs(explicit.timeS - currentS) < run.elapsedS * 0.14) {
        return explicit;
      }
    }
    let latest = run.events[0] ?? null;
    for (const ev of run.events) {
      if (ev.timeS <= currentS + 20) latest = ev;
    }
    return latest;
  })();

  const seekToClientX = (clientX: number) => {
    const el = barRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    const nextS = Math.round(ratio * run.elapsedS);
    setCurrentS(nextS);
    if (run.media.kind === 'video' && videoRef.current) {
      videoRef.current.currentTime = nextS;
    }
  };

  const jumpToEvent = (ev: ReplayEvent) => {
    setCurrentS(ev.timeS);
    setSelectedEventId(ev.id);
    if (run.media.kind === 'video' && videoRef.current) {
      videoRef.current.currentTime = ev.timeS;
    }
  };

  const jumpAdjacent = (dir: -1 | 1) => {
    if (visibleEvents.length === 0) return;
    const idx = visibleEvents.findIndex((e) => e.timeS >= currentS - 1);
    const targetIdx =
      dir === 1
        ? idx === -1
          ? 0
          : Math.min(visibleEvents.length - 1, idx + 1)
        : idx <= 0
          ? 0
          : idx - 1;
    jumpToEvent(visibleEvents[targetIdx]);
  };

  const hoveredEvent = run.events.find((e) => e.id === hoveredEventId) || null;

  const upperMarkers = spreadMarkerPositions(
    visibleEvents.filter(
      (e) => e.kind === 'advancement' || e.kind === 'craft' || e.kind === 'special',
    ),
    run.elapsedS,
  );

  const lowerMarkers = spreadMarkerPositions(
    visibleEvents.filter(
      (e) => e.kind === 'death' || e.kind === 'near_death' || e.kind === 'code',
    ),
    run.elapsedS,
  );

  return createPortal(
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/82 p-3 backdrop-blur-md sm:p-5"
      onClick={onClose}
    >
      <div
        className="flex max-h-[94vh] w-full max-w-6xl flex-col overflow-hidden rounded-[4px] border-2 border-white/15 bg-[#0c1018] text-slate-100 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Modal Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 bg-[#121826] px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <AdvancementBadge
              icon={run.targetIcon}
              frame={run.targetFrame}
              state="unlocked"
              size={38}
            />
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-mc text-base font-bold text-white sm:text-lg">
                  {lang === 'zh' ? run.targetTitleZh : run.targetTitleEn}
                </h3>
                <span className="font-mono-tech rounded border border-amber-300/35 bg-amber-400/10 px-2 py-0.5 text-xs font-semibold text-amber-200">
                  {run.phase === 'pilot'
                    ? lang === 'zh'
                      ? '先导实验'
                      : 'Pilot Run'
                    : lang === 'zh'
                      ? '正式实验'
                      : 'Formal Run'}
                </span>
                {run.media.kind === 'frames' && (
                  <span className="font-mono-tech rounded border border-sky-400/30 bg-sky-500/10 px-2 py-0.5 text-xs text-sky-200">
                    {lang === 'zh' ? '真实逐帧回放' : 'Frame-by-Frame Replay'}
                  </span>
                )}
              </div>
              <div className="font-mono-tech mt-0.5 text-xs text-slate-400">
                {sys.displayName} · {lang === 'zh' ? '耗时' : 'Time'}{' '}
                <span className="text-emerald-300">{formatWallClock(run.elapsedS)}</span> ·{' '}
                {lang === 'zh' ? `${run.deaths} 次死亡` : `${run.deaths} deaths`} ·{' '}
                {lang === 'zh' ? `${run.scriptsWritten} 个自编程序` : `${run.scriptsWritten} scripts`}
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="rounded-[3px] border border-white/15 bg-white/5 p-1.5 text-slate-300 transition hover:border-white/35 hover:text-white"
            aria-label="Close Replay"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Main Scrollable Content: Player + Integrated MC XP Bar + Event Details */}
        <div className="grid flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-12">
          {/* Left 8 Cols: Video / Frame Player + MC Experience Bar Scrubber */}
          <div className="flex flex-col border-b border-white/10 p-4 sm:p-5 lg:col-span-8 lg:border-b-0 lg:border-r">
            {/* 16:9 Viewport */}
            <div className="relative aspect-video w-full overflow-hidden rounded-[4px] border border-white/15 bg-black shadow-lg">
              {run.media.kind === 'video' ? (
                <video
                  ref={videoRef}
                  src={run.media.videoSrc}
                  poster={run.media.posterSrc}
                  muted
                  playsInline
                  onTimeUpdate={(e) => setCurrentS(e.currentTarget.currentTime)}
                  className="h-full w-full object-cover"
                />
              ) : (
                activeFrame && (
                  <img
                    src={activeFrame.src}
                    alt={lang === 'zh' ? activeFrame.labelZh : activeFrame.labelEn}
                    className="h-full w-full object-cover transition-opacity duration-200"
                    style={{ filter: activeFrame.filter }}
                  />
                )
              )}

              {/* Top-left Vanilla Toast Badge */}
              <div className="mc-toast absolute left-3 top-3 inline-flex items-center gap-2 rounded-[2px] px-2.5 py-1.5">
                <PixelIcon icon={run.targetIcon} size={20} />
                <span className="font-mc text-xs font-bold text-white">
                  {lang === 'zh' ? run.targetTitleZh : run.targetTitleEn}
                </span>
              </div>

              {/* Top-right Live Wall-Clock */}
              <div className="font-mono-tech absolute right-3 top-3 rounded bg-black/75 px-2.5 py-1 text-xs font-semibold text-amber-300 backdrop-blur-sm">
                {formatWallClock(currentS)} / {formatWallClock(run.elapsedS)}
              </div>

              {/* Bottom caption overlay */}
              {activeFrame && (
                <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 via-black/65 to-transparent px-4 pb-3 pt-8">
                  <div className="font-mono-tech text-xs font-semibold text-emerald-300">
                    {lang === 'zh' ? activeFrame.labelZh : activeFrame.labelEn}
                  </div>
                  <p className="mt-0.5 text-xs text-slate-200">
                    {lang === 'zh' ? activeFrame.captionZh : activeFrame.captionEn}
                  </p>
                </div>
              )}
            </div>

            {/* Integrated Minecraft Experience Bar Scrubber + Top/Bottom Event Icons */}
            <div className="mt-5 rounded-[4px] border border-white/10 bg-[#111724] px-4 pb-4 pt-3">
              {/* Hover / Active Event Tooltip Banner */}
              <div className="mb-3 flex min-h-[28px] items-center justify-between gap-2 text-xs">
                {hoveredEvent ? (
                  <div className="flex items-center gap-2 text-amber-200">
                    <EventMarkerIcon ev={hoveredEvent} size={16} />
                    <span className="font-mono-tech font-semibold">
                      {formatWallClock(hoveredEvent.timeS)}
                    </span>
                    <span className="font-semibold text-white">
                      {lang === 'zh' ? hoveredEvent.titleZh : hoveredEvent.titleEn}
                    </span>
                  </div>
                ) : activeEvent ? (
                  <div className="flex items-center gap-2 text-slate-300">
                    <EventMarkerIcon ev={activeEvent} size={16} />
                    <span className="font-mono-tech text-emerald-300">
                      {formatWallClock(activeEvent.timeS)}
                    </span>
                    <span className="truncate font-medium text-white">
                      {lang === 'zh' ? activeEvent.titleZh : activeEvent.titleEn}
                    </span>
                  </div>
                ) : (
                  <span className="text-slate-500">—</span>
                )}
                <span className="font-mono-tech shrink-0 text-xs text-slate-400">
                  {lang === 'zh' ? '悬停图标查看 · 点击跳转' : 'Hover icons · Click to jump'}
                </span>
              </div>

              {/* Upper Row: Positive / Milestone Icons (Advancements, Craft, Special) */}
              <div className="relative h-7 w-full">
                {upperMarkers.map(({ ev, leftPct }) => {
                  const isActive = activeEvent?.id === ev.id;
                  return (
                    <button
                      key={ev.id}
                      type="button"
                      onClick={() => jumpToEvent(ev)}
                      onMouseEnter={() => setHoveredEventId(ev.id)}
                      onMouseLeave={() => setHoveredEventId(null)}
                      style={{ left: `${leftPct}%` }}
                      className={`absolute bottom-0.5 flex h-6 w-6 -translate-x-1/2 items-center justify-center rounded transition hover:z-20 hover:scale-125 ${
                        isActive
                          ? 'z-10 scale-115 bg-amber-400/25 ring-1 ring-amber-300'
                          : 'bg-black/45 hover:bg-white/15'
                      }`}
                      title={`${formatWallClock(ev.timeS)} ${lang === 'zh' ? ev.titleZh : ev.titleEn}`}
                    >
                      <EventMarkerIcon ev={ev} size={18} />
                    </button>
                  );
                })}
              </div>

              {/* Authentic Segmented Minecraft Experience Bar! */}
              <div
                ref={barRef}
                onMouseDown={(e) => {
                  setDragging(true);
                  seekToClientX(e.clientX);
                }}
                onMouseMove={(e) => {
                  if (dragging) seekToClientX(e.clientX);
                }}
                onMouseUp={() => setDragging(false)}
                onMouseLeave={() => setDragging(false)}
                className="relative my-1 h-4 w-full cursor-pointer select-none overflow-hidden rounded-[2px] border-2 border-[#11151d] bg-[#1f2937] shadow-[inset_0_2px_4px_rgba(0,0,0,0.85)]"
              >
                {/* Green XP Fill */}
                <div
                  className="absolute inset-y-0 left-0 bg-gradient-to-r from-[#4ade80] via-[#84cc16] to-[#bef264] transition-all duration-100"
                  style={{ width: `${pct}%` }}
                />

                {/* Confirmed Gray Pause Spans */}
                {run.pauseSpans.map((ps, i) => {
                  const l = (ps.startS / Math.max(1, run.elapsedS)) * 100;
                  const w = ((ps.endS - ps.startS) / Math.max(1, run.elapsedS)) * 100;
                  return (
                    <div
                      key={i}
                      style={{ left: `${l}%`, width: `${w}%` }}
                      className="absolute inset-y-0 bg-slate-500/85"
                      title={lang === 'zh' ? '已确认暂停时段' : 'Confirmed Pause'}
                    />
                  );
                })}

                {/* Classic 18 Vanilla XP Bar Segment Ticks */}
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-0"
                  style={{
                    backgroundImage:
                      'repeating-linear-gradient(90deg, transparent 0, transparent calc(5.555% - 1px), rgba(10,14,20,0.75) calc(5.555% - 1px), rgba(10,14,20,0.75) 5.555%)',
                  }}
                />

                {/* Playhead Cursor */}
                <div
                  className="pointer-events-none absolute inset-y-0 w-1 -translate-x-1/2 bg-white shadow-[0_0_8px_#fff]"
                  style={{ left: `${pct}%` }}
                />
              </div>

              {/* Lower Row: Danger & Code Icons (Deaths, Near-Death Half Heart, Book & Quill Code) */}
              <div className="relative h-7 w-full">
                {lowerMarkers.map(({ ev, leftPct }) => {
                  const isActive = activeEvent?.id === ev.id;
                  return (
                    <button
                      key={ev.id}
                      type="button"
                      onClick={() => jumpToEvent(ev)}
                      onMouseEnter={() => setHoveredEventId(ev.id)}
                      onMouseLeave={() => setHoveredEventId(null)}
                      style={{ left: `${leftPct}%` }}
                      className={`absolute top-0.5 flex h-6 w-6 -translate-x-1/2 items-center justify-center rounded transition hover:z-20 hover:scale-125 ${
                        isActive
                          ? 'z-10 scale-115 bg-sky-400/25 ring-1 ring-sky-300'
                          : 'bg-black/45 hover:bg-white/15'
                      }`}
                      title={`${formatWallClock(ev.timeS)} ${lang === 'zh' ? ev.titleZh : ev.titleEn}`}
                    >
                      <EventMarkerIcon ev={ev} size={18} />
                    </button>
                  );
                })}
              </div>

              {/* Playback Toolbar + Legend */}
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-3">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => jumpAdjacent(-1)}
                    className="rounded-[2px] border border-white/15 bg-white/5 p-1.5 text-slate-300 hover:border-white/35 hover:text-white"
                    title={lang === 'zh' ? '上一事件' : 'Previous Event'}
                  >
                    <SkipBack className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => setPlaying((p) => !p)}
                    className="inline-flex items-center gap-1.5 rounded-[2px] bg-emerald-400 px-3 py-1.5 text-xs font-bold text-slate-950 transition hover:bg-emerald-300"
                  >
                    {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                    <span>{playing ? (lang === 'zh' ? '暂停' : 'Pause') : lang === 'zh' ? '播放' : 'Play'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => jumpAdjacent(1)}
                    className="rounded-[2px] border border-white/15 bg-white/5 p-1.5 text-slate-300 hover:border-white/35 hover:text-white"
                    title={lang === 'zh' ? '下一事件' : 'Next Event'}
                  >
                    <SkipForward className="h-3.5 w-3.5" />
                  </button>

                  {/* Playback Speed Selector */}
                  <div className="ml-1 inline-flex rounded-[2px] border border-white/15 bg-black/35 p-0.5">
                    {SPEEDS.map((sp) => (
                      <button
                        key={sp}
                        type="button"
                        onClick={() => setSpeed(sp)}
                        className={`font-mono-tech rounded px-2 py-0.5 text-xs font-semibold transition ${
                          speed === sp ? 'bg-white text-slate-950' : 'text-slate-400 hover:text-white'
                        }`}
                      >
                        {sp}×
                      </button>
                    ))}
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => setHighlightsOnly((v) => !v)}
                  className={`inline-flex items-center gap-1.5 rounded-[2px] border px-2.5 py-1 text-xs font-medium transition ${
                    highlightsOnly
                      ? 'border-amber-300/60 bg-amber-400/15 text-amber-200'
                      : 'border-white/15 bg-white/5 text-slate-300 hover:border-white/35 hover:text-white'
                  }`}
                >
                  <Filter className="h-3.5 w-3.5" />
                  <span>{lang === 'zh' ? '仅看精彩事件' : 'Highlights Only'}</span>
                </button>
              </div>
            </div>
          </div>

          {/* Right 4 Cols: Chronological Event Log & Code Inspector */}
          <div className="flex flex-col p-4 sm:p-5 lg:col-span-4">
            <div className="mb-3 flex items-center justify-between">
              <span className="font-mono-tech text-xs font-semibold uppercase tracking-wider text-slate-400">
                {lang === 'zh' ? `真实事件时间轴 (${visibleEvents.length})` : `Event Timeline (${visibleEvents.length})`}
              </span>
              <span className="font-mono-tech text-xs text-slate-500">
                {lang === 'zh' ? `种子 ${run.worldId}` : `World ${run.worldId}`}
              </span>
            </div>

            {/* Event Icon Legend Strip */}
            <div className="mb-3 flex flex-wrap gap-2 rounded-[3px] border border-white/10 bg-black/30 px-2.5 py-2 text-xs text-slate-400">
              <span className="inline-flex items-center gap-1">
                <PixelIcon icon="iron_ingot" size={13} />
                {lang === 'zh' ? '进度' : 'Adv.'}
              </span>
              <span className="inline-flex items-center gap-1">
                <PixelHalfHeart size={13} />
                {lang === 'zh' ? '濒死' : 'Near Death'}
              </span>
              <span className="inline-flex items-center gap-1">
                <PixelIcon icon="skeleton_skull" size={13} />
                {lang === 'zh' ? '死亡' : 'Death'}
              </span>
              <span className="inline-flex items-center gap-1">
                <PixelIcon icon="book_and_quill" size={13} />
                {lang === 'zh' ? '编写程序' : 'Script'}
              </span>
              <span className="inline-flex items-center gap-1">
                <PixelIcon icon="crafting_table" size={13} />
                {lang === 'zh' ? '关键合成' : 'Craft'}
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="inline-block h-2.5 w-3 rounded-[1px] bg-slate-500" />
                {lang === 'zh' ? '暂停' : 'Pause'}
              </span>
            </div>

            <div className="dag-scroll max-h-[380px] flex-1 space-y-2 overflow-y-auto pr-1">
              {visibleEvents.map((ev) => {
                const isActive = activeEvent?.id === ev.id;
                return (
                  <button
                    key={ev.id}
                    type="button"
                    onClick={() => jumpToEvent(ev)}
                    className={`w-full rounded-[3px] border p-2.5 text-left transition ${
                      isActive
                        ? 'border-emerald-400/50 bg-emerald-500/12'
                        : 'border-white/8 bg-white/[0.02] hover:border-white/25 hover:bg-white/[0.05]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <EventMarkerIcon ev={ev} size={18} />
                        <span className="truncate text-xs font-semibold text-white">
                          {lang === 'zh' ? ev.titleZh : ev.titleEn}
                        </span>
                      </div>
                      <span className="font-mono-tech shrink-0 text-xs text-slate-400">
                        {formatWallClock(ev.timeS)}
                      </span>
                    </div>
                    <p className="mt-1 text-xs leading-relaxed text-slate-300">
                      {lang === 'zh' ? ev.detailZh : ev.detailEn}
                    </p>
                  </button>
                );
              })}
            </div>

            {/* Code snippet viewer when active event has real agent-written code */}
            {activeEvent?.codeSnippet && (
              <div className="mt-3 overflow-hidden rounded-[3px] border border-emerald-400/30 bg-[#090d14]">
                <div className="flex items-center gap-1.5 border-b border-white/10 bg-[#121a28] px-3 py-1.5 text-xs font-semibold text-emerald-300">
                  <Code2 className="h-3.5 w-3.5" />
                  <span>{lang === 'zh' ? '该时刻智能体自写原代码' : 'Agent-Authored Script'}</span>
                </div>
                <pre className="font-mono-tech max-h-36 overflow-auto p-2.5 text-xs leading-relaxed text-slate-200">
                  {activeEvent.codeSnippet}
                </pre>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
};
