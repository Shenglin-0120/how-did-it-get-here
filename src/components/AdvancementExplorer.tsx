import React, { useMemo, useState } from 'react';
import { Play } from 'lucide-react';
import {
  ADVANCEMENTS,
  TAB_META,
  type AdvancementNode,
  type AdvancementTab,
} from '../data/advancements';
import {
  AGENT_SYSTEMS,
  BENCHMARK_RUNS,
  computeDashboardData,
  formatWallClock,
  getSystemMeta,
  type BenchmarkRun,
  type NodeEvalStatus,
  type SystemId,
} from '../data/benchmarkRuns';
import { AdvancementBadge, PixelIcon } from './PixelIcons';
import { SectionHeading } from './SectionHeading';
import { asset, assetUrl } from '../lib/asset';

interface LayoutNode {
  node: AdvancementNode;
  x: number;
  y: number;
  depth: number;
}

const COL_GAP = 120;
const ROW_GAP = 86;
const PAD_X = 56;
const PAD_Y = 50;

function computeTreeLayout(nodes: AdvancementNode[]): {
  placed: LayoutNode[];
  edges: Array<{ from: LayoutNode; to: LayoutNode }>;
  width: number;
  height: number;
} {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const childrenMap = new Map<string, AdvancementNode[]>();
  const roots: AdvancementNode[] = [];

  for (const n of nodes) {
    if (n.parent && byId.has(n.parent)) {
      const list = childrenMap.get(n.parent) || [];
      list.push(n);
      childrenMap.set(n.parent, list);
    } else {
      roots.push(n);
    }
  }

  const subtreeSize = new Map<string, number>();
  const getSize = (id: string): number => {
    if (subtreeSize.has(id)) return subtreeSize.get(id)!;
    const ch = childrenMap.get(id) || [];
    const s = 1 + ch.reduce((acc, c) => acc + getSize(c.id), 0);
    subtreeSize.set(id, s);
    return s;
  };
  for (const ch of childrenMap.values()) {
    ch.sort((a, b) => getSize(b.id) - getSize(a.id) || a.id.localeCompare(b.id));
  }

  let nextRow = 0;
  const placedMap = new Map<string, LayoutNode>();

  const dfs = (n: AdvancementNode, depth: number): number => {
    const ch = childrenMap.get(n.id) || [];
    let row: number;
    if (ch.length === 0) {
      row = nextRow++;
    } else {
      const childRows = ch.map((c) => dfs(c, depth + 1));
      row = (childRows[0] + childRows[childRows.length - 1]) / 2;
    }
    const ln: LayoutNode = {
      node: n,
      x: PAD_X + depth * COL_GAP,
      y: PAD_Y + row * ROW_GAP,
      depth,
    };
    placedMap.set(n.id, ln);
    return row;
  };

  for (const r of roots) {
    dfs(r, 0);
  }

  const placed = Array.from(placedMap.values());
  const edges: Array<{ from: LayoutNode; to: LayoutNode }> = [];
  for (const p of placed) {
    if (p.node.parent && placedMap.has(p.node.parent)) {
      edges.push({ from: placedMap.get(p.node.parent)!, to: p });
    }
  }

  const maxX = placed.reduce((m, p) => Math.max(m, p.x), 400);
  const maxY = placed.reduce((m, p) => Math.max(m, p.y), 260);

  return {
    placed,
    edges,
    width: maxX + PAD_X + 120,
    height: maxY + PAD_Y + 64,
  };
}

interface Props {
  lang: 'en' | 'zh';
  onOpenReplay: (run: BenchmarkRun) => void;
}

const TABS: AdvancementTab[] = ['story', 'nether', 'end', 'adventure', 'husbandry'];

/**
 * Renders a dashboard-status advancement badge:
 *   - Gray: Untested (clear vanilla item icon over unobtained gray frame)
 *   - Blue: Evaluated, no independent completion yet
 *   - Gold: Independently completed by at least one agent
 *   - Purple Border: Has a featured interactive gameplay replay!
 */
const DashboardNodeBadge: React.FC<{
  icon: string;
  frame: AdvancementNode['frame'];
  status: NodeEvalStatus;
  hasReplay: boolean;
  size: number;
  selected: boolean;
}> = ({ icon, frame, status, hasReplay, size, selected }) => {
  const isCompleted = status === 'completed';
  const isAttempted = status === 'attempted';
  const frameSrc = asset(`/mc-icons/frames/${frame}_frame_${isCompleted ? 'obtained' : 'unobtained'}.png`);
  const iconPx = Math.round(size * 0.62);

  const frameFilter = (() => {
    if (isCompleted) {
      return 'drop-shadow(0 0 10px rgba(250, 204, 21, 0.65))';
    }
    if (isAttempted) {
      return 'sepia(1) hue-rotate(175deg) saturate(2.8) brightness(1.1) drop-shadow(0 0 8px rgba(56, 189, 248, 0.55))';
    }
    // Untested gray: clean legible vanilla unobtained frame
    return 'brightness(0.84) contrast(1.05)';
  })();

  return (
    <div
      className={`relative inline-flex shrink-0 items-center justify-center rounded-[2px] select-none transition-transform duration-150 ${
        selected ? 'scale-110 ring-2 ring-white' : ''
      } ${
        hasReplay
          ? 'ring-2 ring-fuchsia-400 shadow-[0_0_16px_rgba(217,70,239,0.75)]'
          : ''
      }`}
      style={{ width: size, height: size }}
    >
      <img
        src={frameSrc}
        alt={`${frame} frame`}
        width={size}
        height={size}
        draggable={false}
        className="pixel-crisp pointer-events-none absolute inset-0 h-full w-full"
        style={{ filter: frameFilter }}
      />
      <div
        className={`relative z-10 flex items-center justify-center ${
          status === 'untested' ? 'opacity-85' : ''
        }`}
      >
        <PixelIcon icon={icon} size={iconPx} />
      </div>
    </div>
  );
};

export const AdvancementExplorer: React.FC<Props> = ({ lang, onOpenReplay }) => {
  // Default to `story` (Minecraft 主线) so visitors immediately see golden + purple replay nodes!
  const [activeTab, setActiveTab] = useState<AdvancementTab>('story');
  const [selectedId, setSelectedId] = useState<string>('story/form_obsidian');
  const [filterSystem, setFilterSystem] = useState<SystemId | 'all'>('all');

  const dashboard = useMemo(
    () => computeDashboardData(BENCHMARK_RUNS, filterSystem),
    [filterSystem],
  );

  const tabNodes = useMemo(
    () => ADVANCEMENTS.filter((a) => a.tab === activeTab),
    [activeTab],
  );

  const layout = useMemo(() => computeTreeLayout(tabNodes), [tabNodes]);

  const selectedNode = useMemo(
    () => ADVANCEMENTS.find((a) => a.id === selectedId) || tabNodes[0],
    [selectedId, tabNodes],
  );

  const selectedSummary = selectedNode ? dashboard.byAdvancement[selectedNode.id] : undefined;

  const handleSelectTab = (tab: AdvancementTab) => {
    setActiveTab(tab);
    if (tab === 'story') setSelectedId('story/form_obsidian');
    else if (tab === 'nether') setSelectedId('nether/all_effects');
    else if (tab === 'end') setSelectedId('end/kill_dragon');
    else if (tab === 'adventure') setSelectedId('adventure/spear_many_mobs');
    else setSelectedId('husbandry/tactical_fishing');
  };

  const tabMeta = TAB_META[activeTab];

  return (
    <section id="tree" className="relative py-20 sm:py-24">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          lang={lang}
          icon="diamond_boots"
          advZh="探索的时光"
          advEn="Adventuring Time"
          title={lang === 'en' ? 'All 127 Advancements' : '全部 127 项进度'}
          desc={
            lang === 'en'
              ? 'Every vanilla advancement is a test. Click one to see who has done it, and how.'
              : '原版的每一项进度，都是一道题。点开任意一项，看看谁做到了、怎么做到的。'
          }
        />

        {/* Global 4-Stat Benchmark Progress Strip */}
        <div className="bg-mc-panel panel-lush mb-5 grid grid-cols-2 divide-y divide-emerald-200/12 rounded-[4px] border sm:grid-cols-4 sm:divide-x sm:divide-y-0">
          {[
            {
              val: `${dashboard.stats.evaluatedAdvancements} / 127`,
              labelEn: 'Advancements Evaluated',
              labelZh: '已开展独立评测',
              accent: 'text-sky-300',
            },
            {
              val: `${dashboard.stats.completedAdvancements} / 127`,
              labelEn: 'Independently Completed',
              labelZh: '已独立完成进度',
              accent: 'text-amber-300',
            },
            {
              val: `${dashboard.stats.validRuns}`,
              labelEn: 'Valid Evaluation Runs',
              labelZh: '累计有效评测局数',
              accent: 'text-emerald-300',
            },
            {
              val: `${dashboard.stats.totalPlayHours} h`,
              labelEn: 'Cumulative Play Time',
              labelZh: '累计游戏时长',
              accent: 'text-white',
            },
          ].map((item) => (
            <div key={item.labelEn} className="px-4 py-3.5 sm:px-5">
              <div className={`font-mc text-xl font-bold sm:text-2xl ${item.accent}`}>
                {item.val}
              </div>
              <div className="mt-0.5 text-xs text-emerald-100/75">
                {lang === 'en' ? item.labelEn : item.labelZh}
              </div>
            </div>
          ))}
        </div>

        {/* Model Filter Strip + 4-State Legend */}
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setFilterSystem('all')}
              className={`rounded-[3px] border px-3 py-1.5 text-xs font-semibold transition ${
                filterSystem === 'all'
                  ? 'border-white bg-white text-slate-950'
                  : 'border-emerald-200/20 bg-[#0e1c17]/80 text-emerald-100/85 hover:border-emerald-200/45 hover:text-white'
              }`}
            >
              {lang === 'zh' ? '全部模型汇总' : 'All Systems'}
            </button>
            {AGENT_SYSTEMS.map((sys) => {
              const active = filterSystem === sys.id;
              return (
                <button
                  key={sys.id}
                  type="button"
                  onClick={() => setFilterSystem(sys.id)}
                  className={`inline-flex items-center gap-1.5 rounded-[3px] border px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? 'border-emerald-300 bg-emerald-400/20 text-white'
                      : 'border-emerald-200/20 bg-[#0e1c17]/80 text-emerald-100/80 hover:border-emerald-200/45 hover:text-white'
                  }`}
                >
                  <img src={sys.logo} alt={sys.modelName} className="h-3.5 w-3.5 object-contain" />
                  <span>{sys.modelName}</span>
                </button>
              );
            })}
          </div>

          {/* 4-Color Node State Legend */}
          <div className="font-mono-tech flex flex-wrap items-center gap-3 text-xs text-emerald-100/85">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-[2px] border border-zinc-400 bg-zinc-600" />
              {lang === 'zh' ? '未评测' : 'Untested'}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-[2px] border border-sky-300 bg-sky-500" />
              {lang === 'zh' ? '已测暂无成功' : 'Attempted'}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-[2px] border border-amber-200 bg-amber-400" />
              {lang === 'zh' ? '已独立完成' : 'Completed'}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-[2px] border-2 border-fuchsia-400 bg-transparent shadow-[0_0_6px_rgba(217,70,239,0.8)]" />
              {lang === 'zh' ? '精选回放' : 'Featured Replay'}
            </span>
          </div>
        </div>

        {/* 5 Vanilla Tree Tabs */}
        <div className="mb-4 flex flex-wrap gap-2">
          {TABS.map((t) => {
            const meta = TAB_META[t];
            const nodesInTab = ADVANCEMENTS.filter((a) => a.tab === t);
            const completedInTab = nodesInTab.filter(
              (a) => dashboard.byAdvancement[a.id]?.status === 'completed',
            ).length;
            const active = activeTab === t;
            return (
              <button
                key={t}
                type="button"
                onClick={() => handleSelectTab(t)}
                className={`inline-flex items-center gap-2 rounded-[3px] border px-3.5 py-2 text-sm font-medium shadow-sm transition ${
                  active
                    ? 'border-white bg-white font-semibold text-[#0e1c16]'
                    : 'border-emerald-200/20 bg-[#0e1c16]/85 text-emerald-50/90 backdrop-blur-sm hover:border-emerald-200/45 hover:text-white'
                }`}
              >
                <PixelIcon icon={meta.icon} size={20} />
                <span>{lang === 'en' ? meta.nameEn : meta.nameZh}</span>
                <span
                  className={`font-mono-tech text-xs ${
                    active ? 'text-emerald-800' : 'text-emerald-300/75'
                  }`}
                >
                  {completedInTab > 0 ? `${completedInTab}/${nodesInTab.length}` : nodesInTab.length}
                </span>
              </button>
            );
          })}
        </div>

        {/* Main Vanilla 5-Tree DAG Canvas + Inspector Split */}
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Left 8 cols: Full Unfiltered Vanilla Tree Canvas */}
          <div className="relative overflow-hidden rounded-[4px] border border-emerald-200/25 bg-[#0b1310] shadow-xl lg:col-span-8">
            <div className="flex items-center justify-between border-b border-emerald-200/15 bg-[#101c17] px-4 py-3 text-xs">
              <div className="flex items-center gap-2 font-medium text-emerald-50">
                <PixelIcon icon={tabMeta.icon} size={18} />
                <span>{lang === 'en' ? tabMeta.nameEn : tabMeta.nameZh}</span>
              </div>
              <span className="font-mono-tech text-emerald-200/75">
                {tabNodes.length} {lang === 'en' ? 'vanilla advancements' : '项原版进度'}
              </span>
            </div>

            <div className="dag-scroll relative max-h-[540px] overflow-auto overscroll-contain">
              <div
                className="relative"
                style={{
                  width: layout.width,
                  height: layout.height,
                  minWidth: '100%',
                  backgroundImage: `linear-gradient(rgba(10, 12, 16, 0.38), rgba(10, 12, 16, 0.44)), ${assetUrl(`/mc-textures/adv/${activeTab}.png`)}`,
                  backgroundRepeat: 'repeat',
                  backgroundSize: 'auto, 64px 64px',
                  imageRendering: 'pixelated',
                }}
              >
                <svg
                  width={layout.width}
                  height={layout.height}
                  className="pointer-events-none absolute inset-0"
                >
                  {layout.edges.map(({ from, to }) => {
                    const midX = (from.x + to.x) / 2;
                    return (
                      <path
                        key={`${from.node.id}->${to.node.id}`}
                        d={`M ${from.x} ${from.y} H ${midX} V ${to.y} H ${to.x}`}
                        fill="none"
                        stroke="rgba(255, 255, 255, 0.36)"
                        strokeWidth={3}
                        strokeLinecap="square"
                      />
                    );
                  })}
                </svg>

                {layout.placed.map(({ node, x, y }) => {
                  const isSelected = selectedNode?.id === node.id;
                  const summary = dashboard.byAdvancement[node.id];
                  const status: NodeEvalStatus = summary?.status ?? 'untested';
                  const hasReplay = Boolean(summary?.hasFeaturedReplay);
                  const isApex = node.id === 'nether/all_effects';
                  const badgeSize = isApex ? 56 : 50;

                  return (
                    <button
                      key={node.id}
                      type="button"
                      onClick={() => setSelectedId(node.id)}
                      style={{
                        left: x - badgeSize / 2,
                        top: y - badgeSize / 2,
                      }}
                      className="group absolute flex flex-col items-center focus:outline-none"
                    >
                      <DashboardNodeBadge
                        icon={node.icon}
                        frame={node.frame}
                        status={status}
                        hasReplay={hasReplay}
                        size={badgeSize}
                        selected={isSelected}
                      />
                      <span
                        className={`mt-1.5 ${isApex ? 'max-w-[144px]' : 'max-w-[122px]'} truncate rounded px-1.5 py-0.5 text-xs font-medium leading-tight transition ${
                          isSelected
                            ? 'bg-white text-slate-950 font-semibold'
                            : status === 'completed'
                              ? 'bg-amber-400/20 text-amber-200 ring-1 ring-amber-300/40'
                              : 'bg-black/75 text-zinc-200 group-hover:text-white'
                        }`}
                      >
                        {lang === 'en' ? node.titleEn : node.titleZh}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Right 4 cols: Node Detail & Model Completion Inspector */}
          <div className="bg-mc-panel panel-lush flex flex-col justify-between rounded-[4px] border p-6 lg:col-span-4">
            {selectedNode && (
              <div>
                <div className="flex items-center gap-4">
                  <AdvancementBadge
                    icon={selectedNode.icon}
                    frame={selectedNode.frame}
                    state={selectedSummary?.status === 'completed' ? 'unlocked' : 'locked'}
                    size={62}
                  />
                  <div className="min-w-0 flex-1">
                    <h3 className="text-xl font-bold text-white">
                      {lang === 'en' ? selectedNode.titleEn : selectedNode.titleZh}
                    </h3>
                    <p className="mt-0.5 text-sm text-emerald-100/70">
                      {lang === 'en' ? selectedNode.titleZh : selectedNode.titleEn}
                    </p>
                  </div>
                </div>

                {/* Vanilla Description */}
                <p className="mt-4 rounded-[3px] border border-emerald-200/15 bg-black/35 p-3.5 text-sm leading-relaxed text-emerald-50">
                  {lang === 'en' ? selectedNode.descEn : selectedNode.descZh}
                </p>

                <div className="font-mono-tech mt-2.5 break-all text-xs text-emerald-200/60">
                  minecraft:{selectedNode.id}
                </div>

                {/* Evaluation Status & Per-Model Records */}
                <div className="mt-4 rounded-[3px] border border-emerald-200/15 bg-black/30 p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="font-mono-tech text-xs font-semibold uppercase tracking-wider text-emerald-300">
                      {lang === 'zh' ? '当前评测状态' : 'Evaluation Status'}
                    </span>
                    <span
                      className={`font-mono-tech rounded px-2 py-0.5 text-xs font-semibold ${
                        selectedSummary?.status === 'completed'
                          ? 'bg-amber-400/20 text-amber-200'
                          : selectedSummary?.status === 'attempted'
                            ? 'bg-sky-400/20 text-sky-200'
                            : 'bg-white/10 text-zinc-300'
                      }`}
                    >
                      {selectedSummary?.status === 'completed'
                        ? lang === 'zh'
                          ? '已有智能体独立完成'
                          : 'Completed'
                        : selectedSummary?.status === 'attempted'
                          ? lang === 'zh'
                            ? '已开展评测 · 暂无成功'
                            : 'Attempted'
                          : lang === 'zh'
                            ? '尚未开展独立评测'
                            : 'Not Yet Evaluated'}
                    </span>
                  </div>

                  {selectedSummary && selectedSummary.runs.length > 0 ? (
                    <div className="mt-3 space-y-2.5">
                      {selectedSummary.fastestSuccessS !== null && selectedSummary.fastestSystemId && (
                        <div className="font-mono-tech flex items-center justify-between rounded bg-amber-400/10 px-2.5 py-1.5 text-xs">
                          <span className="text-amber-200">
                            {lang === 'zh' ? '当前最快完成' : 'Fastest Completion'}
                          </span>
                          <span className="font-bold text-white">
                            {formatWallClock(selectedSummary.fastestSuccessS)}
                          </span>
                        </div>
                      )}

                      {selectedSummary.runs.map((r) => {
                        const sys = getSystemMeta(r.systemId);
                        return (
                          <div
                            key={r.id}
                            className="flex items-center justify-between gap-2 rounded-[2px] border border-white/10 bg-white/[0.03] px-2.5 py-2"
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <img src={sys.logo} alt={sys.modelName} className="h-3.5 w-3.5 object-contain" />
                                <span className="truncate text-xs font-semibold text-white">
                                  {sys.modelName}
                                </span>
                              </div>
                              <div className="font-mono-tech mt-0.5 text-xs text-emerald-200/75">
                                {formatWallClock(r.elapsedS)} ·{' '}
                                {r.phase === 'pilot'
                                  ? lang === 'zh'
                                    ? '先导实验'
                                    : 'Pilot'
                                  : lang === 'zh'
                                    ? '正式'
                                    : 'Formal'}
                              </div>
                            </div>

                            <button
                              type="button"
                              onClick={() => onOpenReplay(r)}
                              className="inline-flex shrink-0 items-center gap-1 rounded-[2px] border border-fuchsia-400/50 bg-fuchsia-500/20 px-2.5 py-1 text-xs font-semibold text-fuchsia-200 transition hover:bg-fuchsia-400 hover:text-slate-950"
                            >
                              <Play className="h-3 w-3 fill-current" />
                              <span>{lang === 'zh' ? '看回放' : 'Replay'}</span>
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="mt-2.5 text-xs leading-relaxed text-emerald-100/65">
                      {lang === 'zh'
                        ? '该项进度已纳入 127 项完整图鉴，将在后续评测周期中陆续上线独立实测数据与录像回放。'
                        : 'Included in the full 127-advancement atlas; independent evaluation runs and replays will appear here as testing expands.'}
                    </p>
                  )}
                </div>
              </div>
            )}

            {/* Quick Jumps to Evaluated & Iconic Nodes */}
            <div className="mt-5 border-t border-emerald-200/15 pt-4">
              <div className="font-mono-tech mb-2 text-xs uppercase tracking-wider text-emerald-300/70">
                {lang === 'zh' ? '快速定位' : 'Quick Jump'}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {[
                  { id: 'story/smelt_iron', tab: 'story' as AdvancementTab, en: 'Acquire Hardware', zh: '来硬的 ★' },
                  { id: 'story/form_obsidian', tab: 'story' as AdvancementTab, en: 'Ice Bucket Challenge', zh: '冰桶挑战 ★' },
                  { id: 'nether/all_effects', tab: 'nether' as AdvancementTab, en: 'How Did We Get Here?', zh: '为什么会变成这样呢？' },
                  { id: 'end/kill_dragon', tab: 'end' as AdvancementTab, en: 'Free the End', zh: '解放末地' },
                ].map((q) => (
                  <button
                    key={q.id}
                    type="button"
                    onClick={() => {
                      setActiveTab(q.tab);
                      setSelectedId(q.id);
                    }}
                    className="rounded-[2px] border border-emerald-200/20 bg-white/[0.04] px-2.5 py-1 text-xs text-emerald-100 transition hover:border-emerald-200/45 hover:text-white"
                  >
                    {lang === 'en' ? q.en : q.zh}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};
