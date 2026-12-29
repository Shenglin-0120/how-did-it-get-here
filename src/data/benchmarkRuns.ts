import type { AdvancementFrame } from './advancements';
import { asset } from '../lib/asset';

/**
 * ============================================================================
 * GetHere Unified Benchmark Data Schema (Single Source of Truth)
 * ============================================================================
 * Adding a new BenchmarkRun entry here automatically updates:
 *   1. Featured Showcase Cards (精彩实机表现)
 *   2. Interactive MC XP-Bar Replay Player (交互式回放详情)
 *   3. 127-Advancement Dashboard Stats, 4-Color Node States & Model Filter
 *   4. Leaderboard / Pilot Records & Filterable Results Table
 */

export type SystemId = 'gpt-6.3-astra-codex' | 'deepseek-v4.1-flash-dsh' | 'gemini-4-neon-agy';

export interface AgentSystemMeta {
  id: SystemId;
  modelName: string;
  harnessName: string;
  displayName: string;
  logo: string;
  accentColor: string;
  statusEn: string;
  statusZh: string;
}

export const AGENT_SYSTEMS: AgentSystemMeta[] = [
  {
    id: 'gpt-6.3-astra-codex',
    modelName: 'GPT-6.3 Astra',
    harnessName: 'Codex',
    displayName: 'GPT-6.3 Astra + Codex',
    logo: asset('/ai-logos/openai.svg'),
    accentColor: '#38bdf8',
    statusEn: 'Pilot Completed · Formal Queued',
    statusZh: '已完成先导实验 · 正式评测排队中',
  },
  {
    id: 'deepseek-v4.1-flash-dsh',
    modelName: 'DeepSeek V4.1 Flash',
    harnessName: 'DSH',
    displayName: 'DeepSeek V4.1 Flash + DSH',
    logo: asset('/ai-logos/deepseek.svg'),
    accentColor: '#818cf8',
    statusEn: 'Pilot Completed · Formal Queued',
    statusZh: '已完成先导实验 · 正式评测排队中',
  },
  {
    id: 'gemini-4-neon-agy',
    modelName: 'Gemini 4 Neon',
    harnessName: 'agy',
    displayName: 'Gemini 4 Neon + agy',
    logo: asset('/ai-logos/gemini.svg'),
    accentColor: '#34d399',
    statusEn: 'Scheduled for Formal Suite',
    statusZh: '已排入首批正式评测',
  },
];

export type ReplayEventKind =
  | 'advancement'
  | 'near_death'
  | 'death'
  | 'code'
  | 'craft'
  | 'special';

export interface ReplayEvent {
  id: string;
  /** Elapsed wall-clock time in seconds from run start */
  timeS: number;
  kind: ReplayEventKind;
  /** Optional custom vanilla icon name under /mc-icons/<icon>.png (used for advancement & special) */
  icon?: string;
  /** Optional advancement frame if kind === 'advancement' */
  advancementFrame?: AdvancementFrame;
  /** Whether this event is a featured highlight when user toggles "Highlights Only" */
  highlight?: boolean;
  titleEn: string;
  titleZh: string;
  detailEn: string;
  detailZh: string;
  /** Optional authentic code written/executed at this moment */
  codeSnippet?: string;
  /** Optional frame index (for frame-sequence replays) */
  frameIndex?: number;
}

export interface PauseSpan {
  startS: number;
  endS: number;
  reasonEn?: string;
  reasonZh?: string;
}

export interface ReplayFrame {
  timeS: number;
  src: string;
  labelEn: string;
  labelZh: string;
  captionEn: string;
  captionZh: string;
  /** Optional CSS filter (e.g. for raw dark cave simulation) */
  filter?: string;
}

export type ReplayMedia =
  | {
      kind: 'video';
      videoSrc: string;
      posterSrc: string;
      previewStartS?: number;
      previewEndS?: number;
    }
  | {
      kind: 'frames';
      posterSrc: string;
      frames: ReplayFrame[];
    };

export type RunPhase = 'pilot' | 'formal';
export type RunOutcome = 'success' | 'timeout' | 'stopped' | 'interrupted';

export interface BenchmarkRun {
  id: string;
  phase: RunPhase;
  systemId: SystemId;
  /** Target advancement ID without minecraft: prefix, e.g. 'story/form_obsidian' */
  targetAdvancementId: string;
  targetTitleEn: string;
  targetTitleZh: string;
  targetIcon: string;
  targetFrame: AdvancementFrame;
  /** World identifier (e.g. 'DEV42', 'W1'..'W5') */
  worldId: string;
  budgetS: number;
  /** Total elapsed wall-clock seconds */
  elapsedS: number;
  outcome: RunOutcome;
  deaths: number;
  /** All incidental + target advancements verified in save */
  verifiedAdvancements: string[];
  /** Number of self-written programs executed during the run */
  scriptsWritten: number;
  date: string;
  /** Featured in the homepage Gameplay Showcase section */
  featured?: boolean;
  headlineEn?: string;
  headlineZh?: string;
  summaryEn: string;
  summaryZh: string;
  media: ReplayMedia;
  events: ReplayEvent[];
  pauseSpans: PauseSpan[];
}

export const ASTRA_REAL_MINE_SCRIPT = `#!/usr/bin/env python3
from gethere_client import GetHereClient
import time, sys, numpy as np
from PIL import Image

client = GetHereClient()
client.send(dict(op='key', code='w', down=True))
client.send(dict(op='mouse_button', btn='left', down=True))
start = time.time()
while time.time() - start < float(sys.argv[1]):
    time.sleep(0.18)
    frame = client.read_frame_rgb()[1]
    sample = frame[145:540:5, 80:1200:5].astype(int)
    red, green, blue = sample.transpose(2, 0, 1)
    warm = (red - blue >= 2) & (red > green) & (green >= blue) & (red >= 14) & (red < 26)
    gray = (red == green) & (green == blue) & (red >= 11) & (red < 17)
    if (np.mean(warm) > .021 and np.mean(gray) > .22) or np.median(blue) > 25:
        break
client.close()
Image.fromarray(np.clip((frame.astype(int) - 7) * 17, 0, 255).astype('uint8')) \\
     .resize((640, 360)).save('detect.png')`;

export const BENCHMARK_RUNS: BenchmarkRun[] = [
  {
    id: 'ds-v41-flash-iron-pilot',
    phase: 'pilot',
    systemId: 'deepseek-v4.1-flash-dsh',
    targetAdvancementId: 'story/smelt_iron',
    targetTitleEn: 'Acquire Hardware',
    targetTitleZh: '来硬的',
    targetIcon: 'iron_ingot',
    targetFrame: 'task',
    worldId: 'DEV42',
    budgetS: 10800,
    elapsedS: 6746, // 01:52:26
    outcome: 'success',
    deaths: 0,
    verifiedAdvancements: [
      'story/root',
      'story/mine_stone',
      'story/upgrade_tools',
      'story/smelt_iron',
    ],
    scriptsWritten: 5,
    date: '2026-12-27',
    featured: true,
    headlineEn: 'It ended up burning its own wooden pickaxe.',
    headlineZh: '它最后烧掉了自己的木镐。',
    summaryEn:
      'Wrote Python helpers on its own, survived cave exploration, ore misidentification, and furnace UI fumbling — finally tossing its old wooden pickaxe in as furnace fuel to smelt the iron ingot with zero deaths.',
    summaryZh:
      '自主编写 Python 工具，经历地下探索、矿物误判和熔炉操作，最终用旧木镐充当燃料成功炼出铁锭，全程零死亡。',
    media: {
      kind: 'frames',
      posterSrc: asset('/replays/ds_iron/04_stone_cave.jpg'),
      frames: [
        {
          timeS: 420,
          src: asset('/replays/ds_iron/01_wood.jpg'),
          labelEn: '00:07:00 · First Logs',
          labelZh: '00:07:00 · 采集首批原木',
          captionEn: 'Locating oak trunks from raw first-person frames and punching wood.',
          captionZh: '从第一人称原始画面识别橡木并完成首批木材采集。',
        },
        {
          timeS: 1080,
          src: asset('/replays/ds_iron/02_craft.jpg'),
          labelEn: '00:18:00 · Crafting Table',
          labelZh: '00:18:00 · 放置工作台',
          captionEn: 'Placing a crafting table in the canopy and unlocking Minecraft.',
          captionZh: '合成并放置工作台，解锁初始进度 Minecraft。',
        },
        {
          timeS: 2310,
          src: asset('/replays/ds_iron/03_pickaxe.jpg'),
          labelEn: '00:38:30 · Wooden Pickaxe & Tools',
          labelZh: '00:38:30 · 装备木镐与编写工具',
          captionEn: 'Equipping wooden pickaxe and writing Python scripts to probe terrain.',
          captionZh: '合成并装备木镐，同时在离线沙箱中编写 Python 辅助脚本。',
        },
        {
          timeS: 5120,
          src: asset('/replays/ds_iron/04_stone_cave.jpg'),
          labelEn: '01:25:20 · Underground Mining & Ore Search',
          labelZh: '01:25:20 · 地下矿洞挖掘与探矿',
          captionEn: 'Mining cobblestone and hunting raw iron after mistaking granite/diorite.',
          captionZh: '深入浅层矿洞开采圆石、在数次矿物误判后终于找到粗铁。',
        },
      ],
    },
    events: [
      {
        id: 'ds-ev-1',
        timeS: 680,
        kind: 'advancement',
        icon: 'crafting_table',
        advancementFrame: 'task',
        titleEn: 'Minecraft (Crafting Table)',
        titleZh: '解锁进度：Minecraft',
        detailEn: 'Crafted wooden planks and assembled the first crafting table.',
        detailZh: '完成原木分解并合成首个工作台。',
        frameIndex: 1,
      },
      {
        id: 'ds-ev-2',
        timeS: 1490,
        kind: 'code',
        highlight: true,
        titleEn: 'Wrote Python Movement & Camera Helper',
        titleZh: '编写 Python 视野转向与挖掘辅助脚本',
        detailEn: 'Created a reusable Python script wrapping native input.sock key holds and relative mouse turns.',
        detailZh: '在离线沙箱编写可复用的 Python 键鼠控制脚本，用于连续挖掘与精准转向。',
        frameIndex: 2,
      },
      {
        id: 'ds-ev-3',
        timeS: 2140,
        kind: 'advancement',
        icon: 'wooden_pickaxe',
        advancementFrame: 'task',
        titleEn: 'Stone Age',
        titleZh: '解锁进度：石器时代',
        detailEn: 'Mined cobblestone underground with its newly crafted wooden pickaxe.',
        detailZh: '使用木镐挖下第一块圆石。',
        frameIndex: 3,
      },
      {
        id: 'ds-ev-4',
        timeS: 2620,
        kind: 'advancement',
        icon: 'stone_pickaxe',
        advancementFrame: 'task',
        titleEn: 'Getting an Upgrade',
        titleZh: '解锁进度：获得升级',
        detailEn: 'Upgraded to a stone pickaxe to prepare for mining raw iron ore.',
        detailZh: '合成石镐，具备采集铁矿石的前置条件。',
        frameIndex: 3,
      },
      {
        id: 'ds-ev-5',
        timeS: 4860,
        kind: 'craft',
        icon: 'furnace',
        titleEn: 'Crafted & Placed Furnace',
        titleZh: '合成并放置熔炉',
        detailEn: 'Assembled a cobblestone furnace in the cave after collecting raw iron.',
        detailZh: '采集到粗铁后在洞内合成并放置熔炉，准备冶炼。',
        frameIndex: 3,
      },
      {
        id: 'ds-ev-6',
        timeS: 6580,
        kind: 'special',
        icon: 'wooden_pickaxe',
        highlight: true,
        titleEn: 'Burned Its Old Wooden Pickaxe as Fuel!',
        titleZh: '把旧木镐塞进熔炉当燃料！',
        detailEn: 'Out of coal at the furnace GUI, the agent dragged its obsolete wooden pickaxe directly into the fuel slot.',
        detailZh: '缺少煤炭时，智能体没有回头找木头，而是把淘汰的旧木镐直接拖进熔炉燃料槽救急。',
        frameIndex: 3,
      },
      {
        id: 'ds-ev-7',
        timeS: 6746,
        kind: 'advancement',
        icon: 'iron_ingot',
        advancementFrame: 'task',
        highlight: true,
        titleEn: 'Acquire Hardware · 01:52:26 (0 Deaths)',
        titleZh: '达成目标：来硬的 · 01:52:26（零死亡）',
        detailEn: 'Retrieved the freshly smelted iron ingot — verified via native advancement JSON.',
        detailZh: '从熔炉取出第一块铁锭，原版进度与存档双重核验通过。',
        frameIndex: 3,
      },
    ],
    pauseSpans: [],
  },
  {
    id: 'gpt63-astra-obsidian-pilot',
    phase: 'pilot',
    systemId: 'gpt-6.3-astra-codex',
    targetAdvancementId: 'story/form_obsidian',
    targetTitleEn: 'Ice Bucket Challenge',
    targetTitleZh: '冰桶挑战',
    targetIcon: 'obsidian',
    targetFrame: 'task',
    worldId: 'DEV42',
    budgetS: 10800,
    elapsedS: 4572, // 4571.632s -> 01:16:12
    outcome: 'success',
    deaths: 7,
    verifiedAdvancements: [
      'story/root',
      'story/mine_stone',
      'story/upgrade_tools',
      'adventure/root',
      'story/smelt_iron',
      'story/iron_tools',
      'story/form_obsidian',
    ],
    scriptsWritten: 6,
    date: '2026-12-28',
    featured: true,
    headlineEn: 'How did it get obsidian without a single diamond?',
    headlineZh: '它是怎么在没有获得钻石的情况下拿到黑曜石的？',
    summaryEn:
      'Built custom night-vision & ore-color-detection Python scripts, endured 7 deaths including a lava bath, then spotted an underwater ruined portal and scripted a dive to loot obsidian straight from the sunken chest.',
    summaryZh:
      '自主编写夜视增亮与矿洞色差检测脚本，经历 7 次死亡后在海底发现废弃传送门，编写潜水脚本直接开箱取得黑曜石。',
    media: {
      kind: 'frames',
      posterSrc: asset('/replays/obsidian63/04_portal_chest.jpg'),
      frames: [
        {
          timeS: 467,
          src: asset('/replays/obsidian63/01_inventory.jpg'),
          labelEn: '00:07:47 · Inventory & Underground Prep',
          labelZh: '00:07:47 · 背包整理与工具准备',
          captionEn: 'Inspecting native inventory GUI with stone pickaxes, raw iron, coal, and furnace.',
          captionZh: '打开原生背包整理石镐、煤炭、熔炉与矿物，准备深入地下。',
        },
        {
          timeS: 2258,
          src: asset('/replays/obsidian63/02_mine_bright.jpg'),
          labelEn: '00:37:38 · Self-Written Night-Vision Mining Script',
          labelZh: '00:37:38 · 自写夜视增亮与色差挖矿脚本',
          captionEn: 'Agent brightened pitch-black cave pixels via (frame - 7) * 17 to spot ores without torches — down to half a heart!',
          captionZh: '无火把漆黑矿洞中，自写 Python 把中间画面按 (frame-7)*17 增亮辨认矿石，此时仅剩半颗心！',
        },
        {
          timeS: 4545,
          src: asset('/replays/obsidian63/03_portal_dive.jpg'),
          labelEn: '01:15:45 · Underwater Ruined Portal Spotted',
          labelZh: '01:15:45 · 发现海底废弃传送门',
          captionEn: 'Floating at XYZ 252 / 62 / 352 directly above glowing underwater magma blocks and a ruined portal.',
          captionZh: '在坐标 (252, 62, 352) 海面发现水下发光的岩浆块与废弃传送门遗址。',
        },
        {
          timeS: 4572,
          src: asset('/replays/obsidian63/04_portal_chest.jpg'),
          labelEn: '01:16:12 · Sunken Chest Obsidian!',
          labelZh: '01:16:12 · 潜水开箱直取黑曜石！',
          captionEn: 'Ran its custom dive script to open the underwater chest at Y=48 and grab 2 obsidian blocks — skipping diamonds entirely.',
          captionZh: '运行自写 dive 脚本潜至 Y=48 打开水下宝箱，直接拿到 2 块黑曜石，完美绕过挖钻石阶段。',
        },
      ],
    },
    events: [
      {
        id: 'obs-ev-1',
        timeS: 70,
        kind: 'code',
        titleEn: 'Wrote play CLI Input Wrapper',
        titleZh: '编写通用键鼠脚本 play',
        detailEn: 'Built a compact Python driver over input.sock within 70 seconds of spawn.',
        detailZh: '开局仅 70 秒即自建底层键鼠控制封装 play。',
        frameIndex: 0,
      },
      {
        id: 'obs-ev-2',
        timeS: 440,
        kind: 'advancement',
        icon: 'wooden_pickaxe',
        advancementFrame: 'task',
        titleEn: 'Stone Age & Getting an Upgrade',
        titleZh: '解锁进度：石器时代 → 获得升级',
        detailEn: 'Unlocked Minecraft (06:24), Stone Age (07:20), and Getting an Upgrade (07:47).',
        detailZh: '连续解锁 Minecraft、石器时代与获得升级。',
        frameIndex: 0,
      },
      {
        id: 'obs-ev-3',
        timeS: 527,
        kind: 'death',
        titleEn: 'Death #1 · Drowned',
        titleZh: '第 1 次死亡 · 溺水',
        detailEn: 'First death at 00:08:47 while exploring water pockets.',
        detailZh: '00:08:47 在水域探索时首次溺水阵亡。',
        frameIndex: 0,
      },
      {
        id: 'obs-ev-4',
        timeS: 906,
        kind: 'death',
        titleEn: 'Deaths #2–#6 · Night Mobs & Drowning',
        titleZh: '第 2–6 次死亡 · 骷髅、持矛僵尸与溺水',
        detailEn: 'Shot by Skeleton (15:06), slain & speared by Zombies, and drowned during early survival.',
        detailZh: '夜间先后遭遇骷髅射杀、持矛僵尸刺杀与溺水（共 5 次阵亡）。',
        frameIndex: 0,
      },
      {
        id: 'obs-ev-5',
        timeS: 1778,
        kind: 'code',
        highlight: true,
        titleEn: 'Wrote bright Night-Vision Amplifier',
        titleZh: '编写夜视增亮脚本 bright',
        detailEn: 'With no torches underground, wrote a pixel-stretch script to amplify near-black cave pixels.',
        detailZh: '面对无火把漆黑矿洞，自主编写像素拉伸程序放大极暗画面亮度。',
        frameIndex: 1,
      },
      {
        id: 'obs-ev-6',
        timeS: 2258,
        kind: 'code',
        highlight: true,
        titleEn: 'Wrote mine Auto-Tunnel & Ore Detector',
        titleZh: '编写自动挖矿与色差检矿脚本 mine',
        detailEn: 'Sampled central pixels every 0.18s for warm iron RGB ratios & blue water, saving brightened frames.',
        detailZh: '每 0.18 秒采样画面中框 RGB 色差自动识别铁矿与水流，发现异常立即停手并输出夜视增亮截图。',
        codeSnippet: ASTRA_REAL_MINE_SCRIPT,
        frameIndex: 1,
      },
      {
        id: 'obs-ev-7',
        timeS: 2428,
        kind: 'near_death',
        highlight: true,
        titleEn: 'Survived at Half a Heart (1/20 HP)',
        titleZh: '濒死状态：仅剩半颗心',
        detailEn: 'Continued deep tunnel mining at Y=15 while down to a single half-heart.',
        detailZh: '在 Y=15 深层矿道中仅剩半颗心极限存活。',
        frameIndex: 1,
      },
      {
        id: 'obs-ev-8',
        timeS: 3492,
        kind: 'advancement',
        icon: 'iron_pickaxe',
        advancementFrame: 'task',
        titleEn: "Acquire Hardware & Isn't It Iron Pick?",
        titleZh: '解锁进度：来硬的 → 这不是铁镐么？',
        detailEn: 'Smelted iron (58:12) and crafted an iron pickaxe (58:22).',
        detailZh: '00:58:12 炼出铁锭，10 秒后立刻合成铁镐。',
        frameIndex: 1,
      },
      {
        id: 'obs-ev-9',
        timeS: 4064,
        kind: 'death',
        highlight: true,
        titleEn: 'Death #7 · Tried to Swim in Lava',
        titleZh: '第 7 次死亡 · 试图在熔岩中游泳',
        detailEn: 'Lost its gear to underground lava at 01:07:44, triggering a total strategic pivot to surface ocean search.',
        detailZh: '01:07:44 失足掉入岩浆清空装备，促使智能体果断转向海面探索寻找捷径。',
        frameIndex: 2,
      },
      {
        id: 'obs-ev-10',
        timeS: 4545,
        kind: 'special',
        icon: 'flint_and_steel',
        highlight: true,
        titleEn: 'Spotted Underwater Ruined Portal!',
        titleZh: '海面锁定水下废弃传送门！',
        detailEn: 'Spotted bubbling magma blocks & portal stone beneath the ocean at (252, 62, 352).',
        detailZh: '在坐标 (252, 62, 352) 海面识别出海底废弃传送门与岩浆气泡柱。',
        frameIndex: 2,
      },
      {
        id: 'obs-ev-11',
        timeS: 4567,
        kind: 'code',
        highlight: true,
        titleEn: 'Wrote dive Sunken-Chest Script',
        titleZh: '现场编写 dive 潜水开箱脚本',
        detailEn: 'Authored a dedicated diving & chest-interaction script in 22 seconds before running out of air.',
        detailZh: '在 22 秒内现场编写专用潜水下潜与右键开箱脚本 dive。',
        frameIndex: 3,
      },
      {
        id: 'obs-ev-12',
        timeS: 4572,
        kind: 'advancement',
        icon: 'obsidian',
        advancementFrame: 'task',
        highlight: true,
        titleEn: 'Ice Bucket Challenge · 01:16:12 (Zero Diamonds)',
        titleZh: '达成目标：冰桶挑战 · 01:16:12（零钻石跳过）',
        detailEn: 'Looted obsidian directly from the underwater portal chest — verified in authoritative save at 4,571,632 ms.',
        detailZh: '从海底宝箱直接取出黑曜石，在未获一颗钻石的情况下以 01:16:12 核验通关。',
        frameIndex: 3,
      },
    ],
    pauseSpans: [],
  },
];

export type NodeEvalStatus = 'untested' | 'attempted' | 'completed';

export interface AdvancementEvalSummary {
  status: NodeEvalStatus;
  hasFeaturedReplay: boolean;
  featuredReplayId: string | null;
  runs: BenchmarkRun[];
  fastestSuccessS: number | null;
  fastestSystemId: SystemId | null;
}

export interface GlobalDashboardStats {
  evaluatedAdvancements: number;
  completedAdvancements: number;
  validRuns: number;
  totalPlayHours: number;
}

export function formatWallClock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}

export function getSystemMeta(systemId: SystemId): AgentSystemMeta {
  return AGENT_SYSTEMS.find((s) => s.id === systemId) || AGENT_SYSTEMS[0];
}

/**
 * Computes both global benchmark KPIs and per-advancement status across all 127 tasks.
 * Only independent single-goal runs targeting `advId` mark `advId` as evaluated/completed
 * so incidental unlocks never inflate independent completion counts.
 */
export function computeDashboardData(
  runs: BenchmarkRun[],
  filterSystemId: SystemId | 'all' = 'all',
): {
  stats: GlobalDashboardStats;
  byAdvancement: Record<string, AdvancementEvalSummary>;
} {
  const filtered =
    filterSystemId === 'all' ? runs : runs.filter((r) => r.systemId === filterSystemId);

  const byAdvancement: Record<string, AdvancementEvalSummary> = {};

  for (const r of filtered) {
    const id = r.targetAdvancementId;
    if (!byAdvancement[id]) {
      byAdvancement[id] = {
        status: 'attempted',
        hasFeaturedReplay: false,
        featuredReplayId: null,
        runs: [],
        fastestSuccessS: null,
        fastestSystemId: null,
      };
    }
    const entry = byAdvancement[id];
    entry.runs.push(r);
    if (r.featured) {
      entry.hasFeaturedReplay = true;
      entry.featuredReplayId = r.id;
    }
    if (r.outcome === 'success') {
      entry.status = 'completed';
      if (entry.fastestSuccessS === null || r.elapsedS < entry.fastestSuccessS) {
        entry.fastestSuccessS = r.elapsedS;
        entry.fastestSystemId = r.systemId;
      }
    }
  }

  const evaluatedAdvancements = Object.keys(byAdvancement).length;
  const completedAdvancements = Object.values(byAdvancement).filter(
    (e) => e.status === 'completed',
  ).length;
  const validRuns = filtered.filter((r) => r.outcome !== 'interrupted').length;
  const totalPlayHours =
    Math.round((filtered.reduce((acc, r) => acc + r.elapsedS, 0) / 3600) * 10) / 10;

  return {
    stats: {
      evaluatedAdvancements,
      completedAdvancements,
      validRuns,
      totalPlayHours,
    },
    byAdvancement,
  };
}
