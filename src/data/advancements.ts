export type AdvancementTab = 'story' | 'nether' | 'end' | 'adventure' | 'husbandry';
export type AdvancementFrame = 'task' | 'goal' | 'challenge';
export type CapabilityTag = '3d-vision' | 'realtime-control' | 'long-horizon' | 'survival-gui' | 'new-mechanics';

export interface AdvancementNode {
  id: string;
  tab: AdvancementTab;
  parent: string | null;
  frame: AdvancementFrame;
  weight: number;
  icon: string;
  hidden: boolean;
  isLeaf: boolean;
  titleEn: string;
  descEn: string;
  titleZh: string;
  descZh: string;
  criteriaCount: number;
  hardPrereqs: string[];
  softPrereqs: string[];
  tags: CapabilityTag[];
}

export const ADVANCEMENTS: AdvancementNode[] = [
  {
    "id": "adventure/adventuring_time",
    "tab": "adventure",
    "parent": "adventure/sleep_in_bed",
    "frame": "challenge",
    "weight": 10,
    "icon": "diamond_boots",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Adventuring Time",
    "descEn": "Discover every biome",
    "titleZh": "探索的时光",
    "descZh": "发现所有的生物群系",
    "criteriaCount": 57,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/sleep_in_bed"
    ],
    "tags": [
      "long-horizon"
    ]
  },
  {
    "id": "adventure/arbalistic",
    "tab": "adventure",
    "parent": "adventure/ol_betsy",
    "frame": "challenge",
    "weight": 10,
    "icon": "crossbow",
    "hidden": true,
    "isLeaf": true,
    "titleEn": "Arbalistic",
    "descEn": "Kill five unique mobs with one crossbow shot",
    "titleZh": "劲弩手",
    "descZh": "用弩一发击杀五种生物",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/ol_betsy"
    ],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "adventure/avoid_vibration",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "sculk_sensor",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Sneak 100",
    "descEn": "Sneak near a Sculk Sensor or Warden to prevent it from detecting you",
    "titleZh": "潜行100级",
    "descZh": "在幽匿感测体或监守者周围潜行以防被它们探测到",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/blowback",
    "tab": "adventure",
    "parent": "adventure/minecraft_trials_edition",
    "frame": "challenge",
    "weight": 10,
    "icon": "wind_charge",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Blowback",
    "descEn": "Kill a Breeze with a deflected Breeze-shot Wind Charge",
    "titleZh": "逆风翻盘",
    "descZh": "反弹旋风人的风弹来击杀旋风人",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/minecraft_trials_edition"
    ],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "adventure/brush_armadillo",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "armadillo_scute",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Isn't It Scute?",
    "descEn": "Get Armadillo Scutes from an Armadillo using a Brush",
    "titleZh": "这不是鳞甲么？",
    "descZh": "用刷子从犰狳身上获得犰狳鳞甲",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/bullseye",
    "tab": "adventure",
    "parent": "adventure/shoot_arrow",
    "frame": "challenge",
    "weight": 10,
    "icon": "target",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Bullseye",
    "descEn": "Hit the bullseye of a Target block from at least 30 meters away",
    "titleZh": "正中靶心",
    "descZh": "从至少30米外射中标靶的靶心",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/shoot_arrow"
    ],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "adventure/craft_decorated_pot_using_only_sherds",
    "tab": "adventure",
    "parent": "adventure/salvage_sherd",
    "frame": "task",
    "weight": 1,
    "icon": "decorated_pot",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Careful Restoration",
    "descEn": "Make a Decorated Pot out of 4 Pottery Sherds",
    "titleZh": "精修细补",
    "descZh": "用4个陶片制作饰纹陶罐",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/salvage_sherd"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/crafters_crafting_crafters",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "crafter",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Crafters Crafting Crafters",
    "descEn": "Be near a Crafter when it crafts a Crafter",
    "titleZh": "合成器合成合成器",
    "descZh": "靠近一个正在合成合成器的合成器",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/fall_from_world_height",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "water_bucket",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Caves & Cliffs",
    "descEn": "Free fall from the top of the world (build limit) to the bottom of the world and survive",
    "titleZh": "上天入地",
    "descZh": "从世界顶部（建筑高度限制处）自由落体，坠至世界底部并存活下来",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/heart_transplanter",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "creaking_heart",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Heart Transplanter",
    "descEn": "Place a Creaking Heart with the correct alignment between two Pale Oak Log blocks",
    "titleZh": "移心接木",
    "descZh": "将嘎枝之心以正确朝向放在两个苍白橡木原木方块中间",
    "criteriaCount": 3,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "new-mechanics"
    ]
  },
  {
    "id": "adventure/hero_of_the_village",
    "tab": "adventure",
    "parent": "adventure/voluntary_exile",
    "frame": "challenge",
    "weight": 10,
    "icon": "white_banner",
    "hidden": true,
    "isLeaf": true,
    "titleEn": "Hero of the Village",
    "descEn": "Successfully defend a village from a raid",
    "titleZh": "村庄英雄",
    "descZh": "成功在袭击中保卫村庄",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/voluntary_exile"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/honey_block_slide",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "honey_block",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Sticky Situation",
    "descEn": "Jump into a Honey Block to break your fall",
    "titleZh": "胶着状态",
    "descZh": "跳入蜂蜜块以缓冲摔落",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/kill_a_mob",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "iron_sword",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Monster Hunter",
    "descEn": "Kill any hostile monster",
    "titleZh": "怪物猎人",
    "descZh": "杀死任意敌对性怪物",
    "criteriaCount": 42,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/kill_all_mobs",
    "tab": "adventure",
    "parent": "adventure/kill_a_mob",
    "frame": "challenge",
    "weight": 10,
    "icon": "diamond_sword",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Monsters Hunted",
    "descEn": "Kill one of every hostile monster",
    "titleZh": "资深怪物猎人",
    "descZh": "杀死每一种敌对性怪物",
    "criteriaCount": 42,
    "hardPrereqs": [
      "end/root",
      "nether/root"
    ],
    "softPrereqs": [
      "adventure/kill_a_mob"
    ],
    "tags": [
      "long-horizon"
    ]
  },
  {
    "id": "adventure/kill_mob_near_sculk_catalyst",
    "tab": "adventure",
    "parent": "adventure/kill_a_mob",
    "frame": "challenge",
    "weight": 10,
    "icon": "sculk_catalyst",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "It Spreads",
    "descEn": "Kill a mob near a Sculk Catalyst",
    "titleZh": "它蔓延了",
    "descZh": "在幽匿催发体附近杀死生物",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/kill_a_mob"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/lighten_up",
    "tab": "adventure",
    "parent": "adventure/minecraft_trials_edition",
    "frame": "task",
    "weight": 1,
    "icon": "copper_bulb",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Lighten Up",
    "descEn": "Scrape a Copper Bulb with an Axe to make it brighter",
    "titleZh": "铜光焕发",
    "descZh": "用斧刮削铜灯来让它变得更亮",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/minecraft_trials_edition"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/lightning_rod_with_villager_no_fire",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "lightning_rod",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Surge Protector",
    "descEn": "Protect a Villager from an undesired shock without starting a fire",
    "titleZh": "电涌保护器",
    "descZh": "在不引发火灾的前提下保护村民免受雷击",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/minecraft_trials_edition",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "chiseled_tuff",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Minecraft: Trial(s) Edition",
    "descEn": "Step foot in a Trial Chamber",
    "titleZh": "Minecraft：试炼版",
    "descZh": "踏入试炼密室",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/ol_betsy",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "crossbow",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Ol' Betsy",
    "descEn": "Shoot a Crossbow",
    "titleZh": "扣下悬刀",
    "descZh": "用弩进行一次射击",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/overoverkill",
    "tab": "adventure",
    "parent": "adventure/minecraft_trials_edition",
    "frame": "challenge",
    "weight": 10,
    "icon": "mace",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Over-Overkill",
    "descEn": "Deal 50 hearts of damage in a single hit using the Mace",
    "titleZh": "天赐良击",
    "descZh": "使用重锤一击造成50颗心的伤害",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/minecraft_trials_edition"
    ],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "adventure/play_jukebox_in_meadows",
    "tab": "adventure",
    "parent": "adventure/sleep_in_bed",
    "frame": "task",
    "weight": 1,
    "icon": "jukebox",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Sound of Music",
    "descEn": "Make the Meadows come alive with the sound of music from a Jukebox",
    "titleZh": "音乐之声",
    "descZh": "用唱片机的音乐声为草甸增添生机",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/sleep_in_bed"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/read_power_of_chiseled_bookshelf",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "chiseled_bookshelf",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "The Power of Books",
    "descEn": "Read the power signal of a Chiseled Bookshelf using a Comparator",
    "titleZh": "知识就是力量",
    "descZh": "使用红石比较器获取雕纹书架的信号强度",
    "criteriaCount": 2,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/revaulting",
    "tab": "adventure",
    "parent": "adventure/under_lock_and_key",
    "frame": "goal",
    "weight": 3,
    "icon": "ominous_trial_key",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Revaulting",
    "descEn": "Unlock an Ominous Vault with an Ominous Trial Key",
    "titleZh": "宝经磨炼",
    "descZh": "用不祥试炼钥匙解锁不祥宝库",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/under_lock_and_key"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/root",
    "tab": "adventure",
    "parent": null,
    "frame": "task",
    "weight": 1,
    "icon": "map",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Adventure",
    "descEn": "Adventure, exploration and combat",
    "titleZh": "冒险",
    "descZh": "冒险、探索与战斗",
    "criteriaCount": 2,
    "hardPrereqs": [],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/salvage_sherd",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "brush",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Respecting the Remnants",
    "descEn": "Brush a Suspicious block to obtain a Pottery Sherd",
    "titleZh": "探古寻源",
    "descZh": "刷扫可疑的方块来获得陶片",
    "criteriaCount": 7,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/shoot_arrow",
    "tab": "adventure",
    "parent": "adventure/kill_a_mob",
    "frame": "task",
    "weight": 1,
    "icon": "bow",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Take Aim",
    "descEn": "Shoot something with an Arrow",
    "titleZh": "瞄准目标",
    "descZh": "用弓箭射点什么",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/kill_a_mob"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/sleep_in_bed",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "red_bed",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Sweet Dreams",
    "descEn": "Sleep in a Bed to change your respawn point",
    "titleZh": "甜蜜的梦",
    "descZh": "在床上睡觉以改变你的重生点",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/sniper_duel",
    "tab": "adventure",
    "parent": "adventure/shoot_arrow",
    "frame": "challenge",
    "weight": 10,
    "icon": "arrow",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Sniper Duel",
    "descEn": "Kill a Skeleton from at least 50 meters away",
    "titleZh": "狙击手的对决",
    "descZh": "从至少50米外射杀一只骷髅",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/shoot_arrow"
    ],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "adventure/spear_many_mobs",
    "tab": "adventure",
    "parent": "adventure/kill_a_mob",
    "frame": "goal",
    "weight": 3,
    "icon": "spear",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Mob Kabob",
    "descEn": "Hit five mobs in the same Charge attack using the Spear",
    "titleZh": "生物串串香",
    "descZh": "用矛在一次冲锋攻击内命中五只生物",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/kill_a_mob"
    ],
    "tags": [
      "new-mechanics",
      "realtime-control"
    ]
  },
  {
    "id": "adventure/spyglass_at_dragon",
    "tab": "adventure",
    "parent": "adventure/spyglass_at_ghast",
    "frame": "task",
    "weight": 1,
    "icon": "spyglass",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Is It a Plane?",
    "descEn": "Look at the Ender Dragon through a Spyglass",
    "titleZh": "那是飞机吗？",
    "descZh": "透过望远镜观察末影龙",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/root"
    ],
    "softPrereqs": [
      "adventure/spyglass_at_ghast"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/spyglass_at_ghast",
    "tab": "adventure",
    "parent": "adventure/spyglass_at_parrot",
    "frame": "task",
    "weight": 1,
    "icon": "spyglass",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Is It a Balloon?",
    "descEn": "Look at a Ghast through a Spyglass",
    "titleZh": "那是气球吗？",
    "descZh": "透过望远镜观察恶魂",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [
      "adventure/spyglass_at_parrot"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/spyglass_at_parrot",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "spyglass",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Is It a Bird?",
    "descEn": "Look at a Parrot through a Spyglass",
    "titleZh": "那是鸟吗？",
    "descZh": "透过望远镜观察鹦鹉",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/summon_iron_golem",
    "tab": "adventure",
    "parent": "adventure/trade",
    "frame": "goal",
    "weight": 3,
    "icon": "carved_pumpkin",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Hired Help",
    "descEn": "Summon an Iron Golem to help defend a village",
    "titleZh": "招募援兵",
    "descZh": "召唤一只铁傀儡来帮忙守卫村庄",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/trade"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/throw_trident",
    "tab": "adventure",
    "parent": "adventure/kill_a_mob",
    "frame": "task",
    "weight": 1,
    "icon": "trident",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "A Throwaway Joke",
    "descEn": "Throw a Trident at something.\nNote: Throwing away your only weapon is not a good idea.",
    "titleZh": "抖包袱",
    "descZh": "往什么东西扔出三叉戟。\n注：别把你唯一的武器也抖掉了。",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/kill_a_mob"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/totem_of_undying",
    "tab": "adventure",
    "parent": "adventure/kill_a_mob",
    "frame": "goal",
    "weight": 3,
    "icon": "totem_of_undying",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Postmortal",
    "descEn": "Use a Totem of Undying to cheat death",
    "titleZh": "超越生死",
    "descZh": "利用不死图腾逃离死神",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/kill_a_mob"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/trade",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "emerald",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "What a Deal!",
    "descEn": "Successfully trade with a Villager",
    "titleZh": "成交！",
    "descZh": "成功与一名村民进行交易",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/trade_at_world_height",
    "tab": "adventure",
    "parent": "adventure/trade",
    "frame": "task",
    "weight": 1,
    "icon": "emerald",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Star Trader",
    "descEn": "Trade with a Villager at the build height limit",
    "titleZh": "星际商人",
    "descZh": "在建筑高度限制处与村民交易",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/trade"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/trim_with_all_exclusive_armor_patterns",
    "tab": "adventure",
    "parent": "adventure/trim_with_any_armor_pattern",
    "frame": "challenge",
    "weight": 10,
    "icon": "silence_armor_trim_smithing_template",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Smithing with Style",
    "descEn": "Apply these smithing templates at least once: Spire, Snout, Rib, Ward, Silence, Vex, Tide, Wayfinder",
    "titleZh": "匠心独具",
    "descZh": "将下列锻造模板都至少使用一次：尖塔、猪鼻、肋骨、监守、幽静、恼鬼、潮汐、向导",
    "criteriaCount": 8,
    "hardPrereqs": [
      "end/root",
      "nether/root"
    ],
    "softPrereqs": [
      "adventure/trim_with_any_armor_pattern"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/trim_with_any_armor_pattern",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "dune_armor_trim_smithing_template",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Crafting a New Look",
    "descEn": "Craft a trimmed armor at a Smithing Table",
    "titleZh": "旧貌锻新颜",
    "descZh": "在锻造台中合成带有纹饰的盔甲",
    "criteriaCount": 18,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/two_birds_one_arrow",
    "tab": "adventure",
    "parent": "adventure/ol_betsy",
    "frame": "challenge",
    "weight": 10,
    "icon": "crossbow",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Two Birds, One Arrow",
    "descEn": "Kill two Phantoms with a piercing Arrow",
    "titleZh": "一箭双雕",
    "descZh": "用一支穿透箭射杀两只幻翼",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/ol_betsy"
    ],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "adventure/under_lock_and_key",
    "tab": "adventure",
    "parent": "adventure/minecraft_trials_edition",
    "frame": "task",
    "weight": 1,
    "icon": "trial_key",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Under Lock and Key",
    "descEn": "Unlock a Vault with a Trial Key",
    "titleZh": "珍藏密敛",
    "descZh": "用试炼钥匙解锁宝库",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/minecraft_trials_edition"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/use_lodestone",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "lodestone",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Country Lode, Take Me Home",
    "descEn": "Use a Compass on a Lodestone",
    "titleZh": "天涯共此石",
    "descZh": "对着磁石使用指南针",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/very_very_frightening",
    "tab": "adventure",
    "parent": "adventure/throw_trident",
    "frame": "task",
    "weight": 1,
    "icon": "trident",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Very Very Frightening",
    "descEn": "Strike a Villager with lightning",
    "titleZh": "魔女审判",
    "descZh": "雷击一名村民",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/throw_trident"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/voluntary_exile",
    "tab": "adventure",
    "parent": "adventure/root",
    "frame": "task",
    "weight": 1,
    "icon": "white_banner",
    "hidden": true,
    "isLeaf": false,
    "titleEn": "Voluntary Exile",
    "descEn": "Kill a raid captain.\nMaybe consider staying away from villages for the time being...",
    "titleZh": "自我放逐",
    "descZh": "杀死一名袭击队长。\n或许该考虑暂时远离村庄……",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/walk_on_powder_snow_with_leather_boots",
    "tab": "adventure",
    "parent": "adventure/sleep_in_bed",
    "frame": "task",
    "weight": 1,
    "icon": "leather_boots",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Light as a Rabbit",
    "descEn": "Walk on Powder Snow... without sinking in it",
    "titleZh": "轻功雪上飘",
    "descZh": "在细雪上行走……并且不陷进去",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/sleep_in_bed"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/what_goes_around_comes_around",
    "tab": "adventure",
    "parent": "adventure/kill_a_mob",
    "frame": "task",
    "weight": 1,
    "icon": "ice_ball",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "What Goes Around Comes Around",
    "descEn": "Kill a Frostbite with an Ice Ball",
    "titleZh": "还掷其身",
    "descZh": "用冰球杀死冻尸",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/kill_a_mob"
    ],
    "tags": [
      "realtime-control",
      "new-mechanics"
    ]
  },
  {
    "id": "adventure/who_needs_rockets",
    "tab": "adventure",
    "parent": "adventure/minecraft_trials_edition",
    "frame": "task",
    "weight": 1,
    "icon": "wind_charge",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Who Needs Rockets?",
    "descEn": "Use a Wind Charge to launch yourself upward 8 blocks",
    "titleZh": "还要啥火箭啊？",
    "descZh": "使用风弹将自己向上弹射8格",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/minecraft_trials_edition"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "adventure/whos_the_pillager_now",
    "tab": "adventure",
    "parent": "adventure/ol_betsy",
    "frame": "task",
    "weight": 1,
    "icon": "crossbow",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Who's the Pillager Now?",
    "descEn": "Give a Pillager a taste of their own medicine",
    "titleZh": "现在谁才是掠夺者？",
    "descZh": "让掠夺者也尝尝弩的滋味",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "adventure/ol_betsy"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "end/dragon_breath",
    "tab": "end",
    "parent": "end/kill_dragon",
    "frame": "goal",
    "weight": 3,
    "icon": "dragon_breath",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "You Need a Mint",
    "descEn": "Collect Dragon's Breath in a Glass Bottle",
    "titleZh": "你需要来点薄荷糖",
    "descZh": "用玻璃瓶收集一些龙息",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/root"
    ],
    "softPrereqs": [
      "end/kill_dragon"
    ],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "end/dragon_egg",
    "tab": "end",
    "parent": "end/kill_dragon",
    "frame": "goal",
    "weight": 3,
    "icon": "dragon_egg",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "The Next Generation",
    "descEn": "Hold the Dragon Egg",
    "titleZh": "下一世代",
    "descZh": "获得龙蛋",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/kill_dragon"
    ],
    "softPrereqs": [],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "end/elytra",
    "tab": "end",
    "parent": "end/find_end_city",
    "frame": "goal",
    "weight": 3,
    "icon": "elytra",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Sky's the Limit",
    "descEn": "Find Elytra",
    "titleZh": "天空即为极限",
    "descZh": "找到鞘翅",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/find_end_city"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "end/enter_end_gateway",
    "tab": "end",
    "parent": "end/kill_dragon",
    "frame": "task",
    "weight": 1,
    "icon": "ender_pearl",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Remote Getaway",
    "descEn": "Escape the island",
    "titleZh": "远程折跃",
    "descZh": "逃离这座岛屿",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/kill_dragon"
    ],
    "softPrereqs": [],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "end/find_end_city",
    "tab": "end",
    "parent": "end/enter_end_gateway",
    "frame": "task",
    "weight": 1,
    "icon": "purpur_block",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "The City at the End of the Game",
    "descEn": "Go on in, what could happen?",
    "titleZh": "在游戏尽头的城市",
    "descZh": "进去吧，又能发生什么呢？",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/root"
    ],
    "softPrereqs": [
      "end/enter_end_gateway"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "end/kill_dragon",
    "tab": "end",
    "parent": "end/root",
    "frame": "task",
    "weight": 1,
    "icon": "dragon_head",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Free the End",
    "descEn": "Good luck",
    "titleZh": "解放末地",
    "descZh": "祝君好运",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/root"
    ],
    "softPrereqs": [],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "end/levitate",
    "tab": "end",
    "parent": "end/find_end_city",
    "frame": "challenge",
    "weight": 10,
    "icon": "shulker_shell",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Great View From Up Here",
    "descEn": "Levitate up 50 blocks from the attacks of a Shulker",
    "titleZh": "这上面的风景不错",
    "descZh": "利用潜影贝的攻击向上飘浮50个方块",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/find_end_city"
    ],
    "softPrereqs": [],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "end/respawn_dragon",
    "tab": "end",
    "parent": "end/kill_dragon",
    "frame": "goal",
    "weight": 3,
    "icon": "end_crystal",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "The End... Again...",
    "descEn": "Respawn the Ender Dragon",
    "titleZh": "结束了…再一次…",
    "descZh": "复活末影龙",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/kill_dragon"
    ],
    "softPrereqs": [],
    "tags": [
      "long-horizon"
    ]
  },
  {
    "id": "end/root",
    "tab": "end",
    "parent": null,
    "frame": "task",
    "weight": 1,
    "icon": "end_stone",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "The End",
    "descEn": "Or the beginning?",
    "titleZh": "末地",
    "descZh": "抑或是起点？",
    "criteriaCount": 1,
    "hardPrereqs": [
      "story/enter_the_end"
    ],
    "softPrereqs": [],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "husbandry/allay_deliver_cake_to_note_block",
    "tab": "husbandry",
    "parent": "husbandry/allay_deliver_item_to_player",
    "frame": "task",
    "weight": 1,
    "icon": "note_block",
    "hidden": true,
    "isLeaf": true,
    "titleEn": "Birthday Song",
    "descEn": "Have an Allay drop a Cake at a Note Block",
    "titleZh": "生日快乐歌",
    "descZh": "让悦灵向音符盒投掷一块蛋糕",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/allay_deliver_item_to_player"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/allay_deliver_item_to_player",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "cookie",
    "hidden": true,
    "isLeaf": false,
    "titleEn": "You've Got a Friend in Me",
    "descEn": "Have an Allay deliver items to you",
    "titleZh": "找到一个好朋友",
    "descZh": "让悦灵向你投掷物品",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/axolotl_in_a_bucket",
    "tab": "husbandry",
    "parent": "husbandry/tactical_fishing",
    "frame": "task",
    "weight": 1,
    "icon": "axolotl_bucket",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "The Cutest Predator",
    "descEn": "Catch an Axolotl in a Bucket",
    "titleZh": "最萌捕食者",
    "descZh": "用铁桶捕获一只美西螈",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/tactical_fishing"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/balanced_diet",
    "tab": "husbandry",
    "parent": "husbandry/plant_seed",
    "frame": "challenge",
    "weight": 10,
    "icon": "apple",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "A Balanced Diet",
    "descEn": "Eat everything that is edible, even if it's not good for you",
    "titleZh": "均衡饮食",
    "descZh": "尝遍天下食材，即便是对身体不好的",
    "criteriaCount": 40,
    "hardPrereqs": [
      "end/root"
    ],
    "softPrereqs": [
      "husbandry/plant_seed"
    ],
    "tags": [
      "long-horizon"
    ]
  },
  {
    "id": "husbandry/bred_all_animals",
    "tab": "husbandry",
    "parent": "husbandry/breed_an_animal",
    "frame": "challenge",
    "weight": 10,
    "icon": "golden_carrot",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Two by Two",
    "descEn": "Breed all the animals!",
    "titleZh": "成双成对",
    "descZh": "繁殖每种动物！",
    "criteriaCount": 26,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/breed_an_animal"
    ],
    "tags": [
      "long-horizon"
    ]
  },
  {
    "id": "husbandry/breed_an_animal",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "wheat",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "The Parrots and the Bats",
    "descEn": "Breed two animals together",
    "titleZh": "我从哪儿来？",
    "descZh": "繁殖一对动物",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/complete_catalogue",
    "tab": "husbandry",
    "parent": "husbandry/tame_an_animal",
    "frame": "challenge",
    "weight": 10,
    "icon": "cod",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "A Complete Catalogue",
    "descEn": "Tame all Cat variants!",
    "titleZh": "百猫全书",
    "descZh": "驯服所有种类的猫！",
    "criteriaCount": 11,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/tame_an_animal"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/feed_snifflet",
    "tab": "husbandry",
    "parent": "husbandry/obtain_sniffer_egg",
    "frame": "task",
    "weight": 1,
    "icon": "torchflower_seeds",
    "hidden": true,
    "isLeaf": false,
    "titleEn": "Little Sniffs",
    "descEn": "Feed a Snifflet",
    "titleZh": "小小嗅探兽",
    "descZh": "喂食一只小嗅探兽",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/obtain_sniffer_egg"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/fishy_business",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "fishing_rod",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Fishy Business",
    "descEn": "Catch a fish",
    "titleZh": "腥味十足的生意",
    "descZh": "钓到一条鱼",
    "criteriaCount": 4,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/froglights",
    "tab": "husbandry",
    "parent": "husbandry/leash_all_frog_variants",
    "frame": "challenge",
    "weight": 10,
    "icon": "verdant_froglight",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "With Our Powers Combined!",
    "descEn": "Have all Froglights in your inventory",
    "titleZh": "相映生辉！",
    "descZh": "在你的物品栏中集齐所有种类的蛙明灯",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [
      "husbandry/leash_all_frog_variants"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/kill_axolotl_target",
    "tab": "husbandry",
    "parent": "husbandry/axolotl_in_a_bucket",
    "frame": "task",
    "weight": 1,
    "icon": "tropical_fish_bucket",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "The Healing Power of Friendship!",
    "descEn": "Team up with an Axolotl and win a fight",
    "titleZh": "友谊的治愈力！",
    "descZh": "与美西螈并肩作战并赢得胜利",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/axolotl_in_a_bucket"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/leash_all_frog_variants",
    "tab": "husbandry",
    "parent": "husbandry/tadpole_in_a_bucket",
    "frame": "task",
    "weight": 1,
    "icon": "lead",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "When the Squad Hops into Town",
    "descEn": "Get each Frog variant on a Lead",
    "titleZh": "呱呱队出动",
    "descZh": "用拴绳拴住所有种类的青蛙",
    "criteriaCount": 3,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/tadpole_in_a_bucket"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/make_a_sign_glow",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "glow_ink_sac",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Glow and Behold!",
    "descEn": "Make the text of any kind of sign glow",
    "titleZh": "眼前一亮！",
    "descZh": "让任意种类告示牌上的文本发光",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/obtain_netherite_hoe",
    "tab": "husbandry",
    "parent": "husbandry/plant_seed",
    "frame": "challenge",
    "weight": 10,
    "icon": "netherite_hoe",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Serious Dedication",
    "descEn": "Use a Netherite Ingot to upgrade a Hoe, and then reevaluate your life choices",
    "titleZh": "终极奉献",
    "descZh": "用下界合金锭升级一把锄，然后重新考虑你的人生抉择",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [
      "husbandry/plant_seed"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/obtain_sniffer_egg",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "sniffer_egg",
    "hidden": true,
    "isLeaf": false,
    "titleEn": "Smells Interesting",
    "descEn": "Obtain a Sniffer Egg",
    "titleZh": "怪味蛋",
    "descZh": "获得嗅探兽蛋",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/place_dried_ghast_in_water",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "dried_ghast",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Stay Hydrated!",
    "descEn": "Place a Dried Ghast block into water to rehydrate it",
    "titleZh": "补水保湿！",
    "descZh": "将失水恶魂方块放在水中",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "new-mechanics"
    ]
  },
  {
    "id": "husbandry/plant_any_sniffer_seed",
    "tab": "husbandry",
    "parent": "husbandry/feed_snifflet",
    "frame": "task",
    "weight": 1,
    "icon": "pitcher_pod",
    "hidden": true,
    "isLeaf": true,
    "titleEn": "Planting the Past",
    "descEn": "Plant any Sniffer seed",
    "titleZh": "播种往事",
    "descZh": "种植任意嗅探兽种子",
    "criteriaCount": 2,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/feed_snifflet"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/plant_seed",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "wheat",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "A Seedy Place",
    "descEn": "Plant a seed and watch it grow",
    "titleZh": "开荒垦地",
    "descZh": "种下种子，见证它的成长",
    "criteriaCount": 7,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/remove_wolf_armor",
    "tab": "husbandry",
    "parent": "husbandry/tame_an_animal",
    "frame": "task",
    "weight": 1,
    "icon": "shears",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Shear Brilliance",
    "descEn": "Remove Wolf Armor from a Wolf using Shears",
    "titleZh": "华丽一剪",
    "descZh": "用剪刀移除狼身上的狼铠",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/tame_an_animal"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/repair_wolf_armor",
    "tab": "husbandry",
    "parent": "husbandry/tame_an_animal",
    "frame": "task",
    "weight": 1,
    "icon": "wolf_armor",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Good as New",
    "descEn": "Repair a damaged Wolf Armor using Armadillo Scutes",
    "titleZh": "完好如初",
    "descZh": "用犰狳鳞甲修复损坏的狼铠",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/tame_an_animal"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/ride_a_boat_with_a_goat",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "oak_boat",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Whatever Floats Your Goat!",
    "descEn": "Get in a Boat and float with a Goat",
    "titleZh": "羊帆起航！",
    "descZh": "与山羊同船共渡",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/root",
    "tab": "husbandry",
    "parent": null,
    "frame": "task",
    "weight": 1,
    "icon": "hay_block",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Husbandry",
    "descEn": "The world is full of friends and food",
    "titleZh": "农牧业",
    "descZh": "这个世界充满朋友与美食",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/safely_harvest_honey",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "honey_bottle",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Bee Our Guest",
    "descEn": "Use a Campfire to collect Honey from a Beehive using a Glass Bottle without aggravating the Bees",
    "titleZh": "与蜂共舞",
    "descZh": "利用营火，在不惊动蜜蜂的情况下，用玻璃瓶从蜂巢收集蜂蜜",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/silk_touch_nest",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "bee_nest",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Total Beelocation",
    "descEn": "Move a Bee Nest, with 3 Bees inside, using Silk Touch",
    "titleZh": "举巢搬迁",
    "descZh": "用精准采集移动住着3只蜜蜂的蜂巢或蜂箱",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/tactical_fishing",
    "tab": "husbandry",
    "parent": "husbandry/fishy_business",
    "frame": "task",
    "weight": 1,
    "icon": "pufferfish_bucket",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Tactical Fishing",
    "descEn": "Catch a Fish... without a Fishing Rod!",
    "titleZh": "战术性钓鱼",
    "descZh": "不用钓鱼竿抓住一条鱼！",
    "criteriaCount": 4,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/fishy_business"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/tadpole_in_a_bucket",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "tadpole_bucket",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Bukkit Bukkit",
    "descEn": "Catch a Tadpole in a Bucket",
    "titleZh": "蚪到桶里来",
    "descZh": "用铁桶捕获一只蝌蚪",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/tame_an_animal",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "lead",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Best Friends Forever",
    "descEn": "Tame an animal",
    "titleZh": "永恒的伙伴",
    "descZh": "驯服一只动物",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/uh_oh",
    "tab": "husbandry",
    "parent": "husbandry/root",
    "frame": "task",
    "weight": 1,
    "icon": "tnt",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Uh-Oh",
    "descEn": "Have a Sulfur Cube absorb a TNT block",
    "titleZh": "坏了",
    "descZh": "让硫方怪吸收TNT方块",
    "criteriaCount": 2,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/root"
    ],
    "tags": [
      "3d-vision",
      "new-mechanics"
    ]
  },
  {
    "id": "husbandry/wax_off",
    "tab": "husbandry",
    "parent": "husbandry/wax_on",
    "frame": "task",
    "weight": 1,
    "icon": "stone_axe",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Wax Off",
    "descEn": "Scrape Wax off of a Copper block!",
    "titleZh": "脱蜡",
    "descZh": "给铜质方块脱蜡！",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/wax_on"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/wax_on",
    "tab": "husbandry",
    "parent": "husbandry/safely_harvest_honey",
    "frame": "task",
    "weight": 1,
    "icon": "honeycomb",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Wax On",
    "descEn": "Apply Honeycomb to a Copper block!",
    "titleZh": "涂蜡",
    "descZh": "将蜜脾涂到铜质方块上！",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/safely_harvest_honey"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "husbandry/whole_pack",
    "tab": "husbandry",
    "parent": "husbandry/tame_an_animal",
    "frame": "challenge",
    "weight": 10,
    "icon": "bone",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "The Whole Pack",
    "descEn": "Tame one of each Wolf variant",
    "titleZh": "群狼聚首",
    "descZh": "驯服所有种类的狼",
    "criteriaCount": 9,
    "hardPrereqs": [],
    "softPrereqs": [
      "husbandry/tame_an_animal"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "nether/all_effects",
    "tab": "nether",
    "parent": "nether/all_potions",
    "frame": "challenge",
    "weight": 10,
    "icon": "bucket",
    "hidden": true,
    "isLeaf": true,
    "titleEn": "How Did We Get Here?",
    "descEn": "Have every effect applied at the same time",
    "titleZh": "为什么会变成这样呢？",
    "descZh": "同时拥有所有状态效果",
    "criteriaCount": 1,
    "hardPrereqs": [
      "end/find_end_city",
      "nether/all_potions"
    ],
    "softPrereqs": [],
    "tags": [
      "long-horizon"
    ]
  },
  {
    "id": "nether/all_potions",
    "tab": "nether",
    "parent": "nether/brew_potion",
    "frame": "challenge",
    "weight": 10,
    "icon": "milk_bucket",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "A Furious Cocktail",
    "descEn": "Have every potion effect applied at the same time",
    "titleZh": "狂乱的鸡尾酒",
    "descZh": "同时拥有所有药水效果",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "nether/brew_potion"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/brew_potion",
    "tab": "nether",
    "parent": "nether/obtain_blaze_rod",
    "frame": "task",
    "weight": 1,
    "icon": "potion",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Local Brewery",
    "descEn": "Brew a Potion",
    "titleZh": "本地酿造厂",
    "descZh": "酿造一瓶药水",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "nether/obtain_blaze_rod"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/charge_respawn_anchor",
    "tab": "nether",
    "parent": "nether/obtain_crying_obsidian",
    "frame": "task",
    "weight": 1,
    "icon": "respawn_anchor",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Not Quite \"Nine\" Lives",
    "descEn": "Charge a Respawn Anchor to the maximum",
    "titleZh": "锚没有九条命",
    "descZh": "为重生锚充满能量",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "nether/obtain_crying_obsidian"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/create_beacon",
    "tab": "nether",
    "parent": "nether/summon_wither",
    "frame": "task",
    "weight": 1,
    "icon": "beacon",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Bring Home the Beacon",
    "descEn": "Construct and place a Beacon",
    "titleZh": "带信标回家",
    "descZh": "建造并放置一个信标",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/summon_wither"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/create_full_beacon",
    "tab": "nether",
    "parent": "nether/create_beacon",
    "frame": "goal",
    "weight": 3,
    "icon": "beacon",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Beaconator",
    "descEn": "Bring a Beacon to full power",
    "titleZh": "信标工程师",
    "descZh": "让一座信标发挥最大功效",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/create_beacon"
    ],
    "softPrereqs": [],
    "tags": [
      "long-horizon"
    ]
  },
  {
    "id": "nether/distract_piglin",
    "tab": "nether",
    "parent": "nether/root",
    "frame": "task",
    "weight": 1,
    "icon": "gold_ingot",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Oooh, Shiny!",
    "descEn": "Distract Piglins with gold",
    "titleZh": "金光闪闪！",
    "descZh": "用金质物品让猪灵分神",
    "criteriaCount": 2,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/explore_nether",
    "tab": "nether",
    "parent": "nether/ride_strider",
    "frame": "challenge",
    "weight": 10,
    "icon": "netherite_boots",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Hot Tourist Destinations",
    "descEn": "Explore all Nether biomes",
    "titleZh": "热门景点",
    "descZh": "探索所有下界生物群系",
    "criteriaCount": 5,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [
      "nether/ride_strider"
    ],
    "tags": [
      "long-horizon"
    ]
  },
  {
    "id": "nether/fast_travel",
    "tab": "nether",
    "parent": "nether/root",
    "frame": "challenge",
    "weight": 10,
    "icon": "map",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Subspace Bubble",
    "descEn": "Use the Nether to travel 7 km in the Overworld",
    "titleZh": "曲速泡",
    "descZh": "利用下界移动对应主世界7千米的距离",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/find_bastion",
    "tab": "nether",
    "parent": "nether/root",
    "frame": "task",
    "weight": 1,
    "icon": "polished_blackstone_bricks",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Those Were the Days",
    "descEn": "Enter a Bastion Remnant",
    "titleZh": "光辉岁月",
    "descZh": "进入堡垒遗迹",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/find_fortress",
    "tab": "nether",
    "parent": "nether/root",
    "frame": "task",
    "weight": 1,
    "icon": "nether_bricks",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "A Terrible Fortress",
    "descEn": "Break your way into a Nether Fortress",
    "titleZh": "阴森的要塞",
    "descZh": "闯入下界要塞",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/get_wither_skull",
    "tab": "nether",
    "parent": "nether/find_fortress",
    "frame": "task",
    "weight": 1,
    "icon": "wither_skeleton_skull",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Spooky Scary Skeleton",
    "descEn": "Obtain a Wither Skeleton's skull",
    "titleZh": "惊悚恐怖骷髅头",
    "descZh": "获得凋灵骷髅的头颅",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/find_fortress"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/loot_bastion",
    "tab": "nether",
    "parent": "nether/find_bastion",
    "frame": "task",
    "weight": 1,
    "icon": "chest",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "War Pigs",
    "descEn": "Loot a Chest in a Bastion Remnant",
    "titleZh": "战猪",
    "descZh": "掠夺堡垒遗迹里的箱子",
    "criteriaCount": 4,
    "hardPrereqs": [
      "nether/find_bastion"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/netherite_armor",
    "tab": "nether",
    "parent": "nether/obtain_ancient_debris",
    "frame": "challenge",
    "weight": 10,
    "icon": "netherite_chestplate",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Cover Me in Debris",
    "descEn": "Get a full suit of Netherite armor",
    "titleZh": "残骸裹身",
    "descZh": "获得一整套下界合金盔甲",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [
      "nether/obtain_ancient_debris"
    ],
    "tags": [
      "long-horizon"
    ]
  },
  {
    "id": "nether/obtain_ancient_debris",
    "tab": "nether",
    "parent": "nether/root",
    "frame": "task",
    "weight": 1,
    "icon": "ancient_debris",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Hidden in the Depths",
    "descEn": "Obtain Ancient Debris",
    "titleZh": "深藏不露",
    "descZh": "获得远古残骸",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/obtain_blaze_rod",
    "tab": "nether",
    "parent": "nether/find_fortress",
    "frame": "task",
    "weight": 1,
    "icon": "blaze_rod",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Into Fire",
    "descEn": "Relieve a Blaze of its rod",
    "titleZh": "与火共舞",
    "descZh": "让烈焰人从烈焰棒中解放吧",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/find_fortress"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/obtain_crying_obsidian",
    "tab": "nether",
    "parent": "nether/root",
    "frame": "task",
    "weight": 1,
    "icon": "crying_obsidian",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Who is Cutting Onions?",
    "descEn": "Obtain Crying Obsidian",
    "titleZh": "谁在切洋葱？",
    "descZh": "获得哭泣的黑曜石",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "nether/root"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/return_to_sender",
    "tab": "nether",
    "parent": "nether/root",
    "frame": "challenge",
    "weight": 10,
    "icon": "fire_charge",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Return to Sender",
    "descEn": "Destroy a Ghast with a fireball",
    "titleZh": "见鬼去吧",
    "descZh": "用一团火球干掉一只恶魂",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "nether/ride_strider",
    "tab": "nether",
    "parent": "nether/root",
    "frame": "task",
    "weight": 1,
    "icon": "warped_fungus_on_a_stick",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "This Boat Has Legs",
    "descEn": "Ride a Strider with a Warped Fungus on a Stick",
    "titleZh": "画船添足",
    "descZh": "手持诡异菌钓竿骑乘炽足兽",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/ride_strider_in_overworld_lava",
    "tab": "nether",
    "parent": "nether/ride_strider",
    "frame": "task",
    "weight": 1,
    "icon": "warped_fungus_on_a_stick",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Feels Like Home",
    "descEn": "Take a Strider for a loooong ride on a lava lake in the Overworld",
    "titleZh": "温暖如家",
    "descZh": "带炽足兽在主世界的熔岩湖上来一场长——途旅行",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [
      "nether/ride_strider"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/root",
    "tab": "nether",
    "parent": null,
    "frame": "task",
    "weight": 1,
    "icon": "red_nether_bricks",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Nether",
    "descEn": "Bring summer clothes",
    "titleZh": "下界",
    "descZh": "记得带夏装",
    "criteriaCount": 1,
    "hardPrereqs": [
      "story/enter_the_nether"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/summon_wither",
    "tab": "nether",
    "parent": "nether/get_wither_skull",
    "frame": "task",
    "weight": 1,
    "icon": "nether_star",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Withering Heights",
    "descEn": "Summon the Wither",
    "titleZh": "凋零山庄",
    "descZh": "召唤凋灵",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/get_wither_skull"
    ],
    "softPrereqs": [],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "nether/uneasy_alliance",
    "tab": "nether",
    "parent": "nether/return_to_sender",
    "frame": "challenge",
    "weight": 10,
    "icon": "ghast_tear",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Uneasy Alliance",
    "descEn": "Rescue a Ghast from the Nether, bring it safely home to the Overworld... and then kill it",
    "titleZh": "脆弱的同盟",
    "descZh": "从下界救出一只恶魂，将其安全地带到主世界……然后干掉它",
    "criteriaCount": 1,
    "hardPrereqs": [
      "nether/root"
    ],
    "softPrereqs": [
      "nether/return_to_sender"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "story/cure_zombie_villager",
    "tab": "story",
    "parent": "story/enter_the_nether",
    "frame": "goal",
    "weight": 3,
    "icon": "golden_apple",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Zombie Doctor",
    "descEn": "Weaken and then cure a Zombie Villager",
    "titleZh": "僵尸科医生",
    "descZh": "弱化并治疗一名僵尸村民",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/enter_the_nether"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/deflect_arrow",
    "tab": "story",
    "parent": "story/obtain_armor",
    "frame": "task",
    "weight": 1,
    "icon": "shield",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Not Today, Thank You",
    "descEn": "Deflect a projectile with a Shield",
    "titleZh": "不吃这套，谢谢",
    "descZh": "用盾牌反弹一个弹射物",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/obtain_armor"
    ],
    "tags": [
      "realtime-control"
    ]
  },
  {
    "id": "story/enchant_item",
    "tab": "story",
    "parent": "story/mine_diamond",
    "frame": "task",
    "weight": 1,
    "icon": "enchanted_book",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Enchanter",
    "descEn": "Enchant an item at an Enchanting Table",
    "titleZh": "附魔师",
    "descZh": "用附魔台附魔一样物品",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/mine_diamond"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/enter_the_end",
    "tab": "story",
    "parent": "story/follow_ender_eye",
    "frame": "task",
    "weight": 1,
    "icon": "end_stone",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "The End?",
    "descEn": "Enter the End Portal",
    "titleZh": "结束了？",
    "descZh": "进入末地传送门",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/follow_ender_eye"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/enter_the_nether",
    "tab": "story",
    "parent": "story/form_obsidian",
    "frame": "task",
    "weight": 1,
    "icon": "flint_and_steel",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "We Need to Go Deeper",
    "descEn": "Build, light and enter a Nether Portal",
    "titleZh": "勇往直下",
    "descZh": "建造、激活并进入一座下界传送门",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/form_obsidian"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/follow_ender_eye",
    "tab": "story",
    "parent": "story/enter_the_nether",
    "frame": "task",
    "weight": 1,
    "icon": "ender_eye",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Eye Spy",
    "descEn": "Follow an Eye of Ender",
    "titleZh": "隔墙有眼",
    "descZh": "跟随末影之眼",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/enter_the_nether"
    ],
    "tags": [
      "3d-vision"
    ]
  },
  {
    "id": "story/form_obsidian",
    "tab": "story",
    "parent": "story/lava_bucket",
    "frame": "task",
    "weight": 1,
    "icon": "obsidian",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Ice Bucket Challenge",
    "descEn": "Obtain a block of Obsidian",
    "titleZh": "冰桶挑战",
    "descZh": "获得一块黑曜石",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/lava_bucket"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/iron_tools",
    "tab": "story",
    "parent": "story/smelt_iron",
    "frame": "task",
    "weight": 1,
    "icon": "iron_pickaxe",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Isn't It Iron Pick?",
    "descEn": "Upgrade your Pickaxe",
    "titleZh": "这不是铁镐么？",
    "descZh": "升级你的镐",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/smelt_iron"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/lava_bucket",
    "tab": "story",
    "parent": "story/smelt_iron",
    "frame": "task",
    "weight": 1,
    "icon": "lava_bucket",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Hot Stuff",
    "descEn": "Fill a Bucket with lava",
    "titleZh": "热腾腾的",
    "descZh": "用铁桶装点熔岩",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/smelt_iron"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/mine_diamond",
    "tab": "story",
    "parent": "story/iron_tools",
    "frame": "task",
    "weight": 1,
    "icon": "diamond",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Diamonds!",
    "descEn": "Acquire diamonds",
    "titleZh": "钻石！",
    "descZh": "获得钻石",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/iron_tools"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/mine_stone",
    "tab": "story",
    "parent": "story/root",
    "frame": "task",
    "weight": 1,
    "icon": "wooden_pickaxe",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Stone Age",
    "descEn": "Mine Stone with your new Pickaxe",
    "titleZh": "石器时代",
    "descZh": "用你的新镐挖掘石头",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/root"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/obtain_armor",
    "tab": "story",
    "parent": "story/smelt_iron",
    "frame": "task",
    "weight": 1,
    "icon": "iron_chestplate",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Suit Up",
    "descEn": "Protect yourself with a piece of iron armor",
    "titleZh": "整装上阵",
    "descZh": "用铁盔甲来保护你自己",
    "criteriaCount": 4,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/smelt_iron"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/root",
    "tab": "story",
    "parent": null,
    "frame": "task",
    "weight": 1,
    "icon": "grass_block",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Minecraft",
    "descEn": "The heart and story of the game",
    "titleZh": "Minecraft",
    "descZh": "游戏的核心与故事",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/shiny_gear",
    "tab": "story",
    "parent": "story/mine_diamond",
    "frame": "task",
    "weight": 1,
    "icon": "diamond_chestplate",
    "hidden": false,
    "isLeaf": true,
    "titleEn": "Cover Me with Diamonds",
    "descEn": "Diamond armor saves lives",
    "titleZh": "钻石护体",
    "descZh": "钻石盔甲能救人",
    "criteriaCount": 4,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/mine_diamond"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/smelt_iron",
    "tab": "story",
    "parent": "story/upgrade_tools",
    "frame": "task",
    "weight": 1,
    "icon": "iron_ingot",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Acquire Hardware",
    "descEn": "Smelt an Iron Ingot",
    "titleZh": "来硬的",
    "descZh": "冶炼出一块铁锭",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/upgrade_tools"
    ],
    "tags": [
      "survival-gui"
    ]
  },
  {
    "id": "story/upgrade_tools",
    "tab": "story",
    "parent": "story/mine_stone",
    "frame": "task",
    "weight": 1,
    "icon": "stone_pickaxe",
    "hidden": false,
    "isLeaf": false,
    "titleEn": "Getting an Upgrade",
    "descEn": "Construct a better Pickaxe",
    "titleZh": "获得升级",
    "descZh": "制作一把更好的镐",
    "criteriaCount": 1,
    "hardPrereqs": [],
    "softPrereqs": [
      "story/mine_stone"
    ],
    "tags": [
      "survival-gui"
    ]
  }
];

export const TAB_META: Record<
  AdvancementTab,
  {
    id: AdvancementTab;
    nameEn: string;
    nameZh: string;
    icon: string;
    accent: string;
    descEn: string;
    descZh: string;
  }
> = {
  story: {
    id: 'story',
    nameEn: 'Minecraft',
    nameZh: 'Minecraft 主线',
    icon: 'grass_block',
    accent: '#22c55e',
    descEn: 'Core survival progression from punching wood to entering The End.',
    descZh: '从空手撸树、熔炼铁器、附魔钻石套到激活末地传送门的核心主线。',
  },
  nether: {
    id: 'nether',
    nameEn: 'Nether',
    nameZh: '下界',
    icon: 'nether_bricks',
    accent: '#f97316',
    descEn: 'High-lethality 3D navigation, ghast parrying, fortresses, and the ultimate How Did We Get Here? apex.',
    descZh: '高危三维探索、恶魂火球反杀、要塞堡垒，以及终极隐藏进度「为什么会变成这样呢？」。',
  },
  end: {
    id: 'end',
    nameEn: 'The End',
    nameZh: '末地',
    icon: 'end_stone',
    accent: '#a855f7',
    descEn: 'Real-time Ender Dragon boss combat, crystal destruction, End Cities, and Elytra flight.',
    descZh: '末影龙高速实时战斗、拆水晶、外岛末地城探索与鞘翅飞行。',
  },
  adventure: {
    id: 'adventure',
    nameEn: 'Adventure',
    nameZh: '冒险',
    icon: 'map',
    accent: '#38bdf8',
    descEn: 'Precision real-time combat, world biome breadth, raids, Trial Chambers, and modern exploration challenges.',
    descZh: '高精度实时战斗、全生物群系探索、试炼密室与各类开放世界冒险挑战。',
  },
  husbandry: {
    id: 'husbandry',
    nameEn: 'Husbandry',
    nameZh: '农牧业',
    icon: 'hay_block',
    accent: '#eab308',
    descEn: 'Fine-grained visual recognition, animal breeding, full-diet foraging, and mob interactions.',
    descZh: '细粒度视觉辨认、全动物繁殖、全食物收集与多样化生物交互。',
  },
};
