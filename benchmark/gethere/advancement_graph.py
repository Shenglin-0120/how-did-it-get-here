#!/usr/bin/env python3
"""
Builds GetHere's 3-layer Vanilla Advancement Dependency Graph directly from an
official Minecraft client.jar:
  1. display_parent : Vanilla UI tab parent-child edge (display only)
  2. hard_prereqs   : Researcher annotations for likely mechanical prerequisites.
                      The judge uses saved advancements for scoring.
  3. soft_prereqs   : Conventional progression edges that have legitimate
                      vanilla shortcuts (e.g. lava-casting Nether portal skips
                      diamond pickaxe; village chest/iron golem skips stone pick)
"""

from __future__ import annotations

import argparse
import collections
import json
import zipfile
from pathlib import Path
from typing import Any

# Proposed mechanical dependencies for analysis of vanilla survival, version 26.4.1.
HARD_PREREQ_OVERRIDES: dict[str, list[str]] = {
    # --- End dimension (cannot exist in End without entering End) ---
    "minecraft:end/root": ["minecraft:story/enter_the_end"],
    "minecraft:end/kill_dragon": ["minecraft:end/root"],
    "minecraft:end/dragon_egg": ["minecraft:end/kill_dragon"],
    "minecraft:end/dragon_breath": ["minecraft:end/root"],
    "minecraft:end/respawn_dragon": ["minecraft:end/kill_dragon"],
    "minecraft:end/enter_end_gateway": ["minecraft:end/kill_dragon"],
    "minecraft:end/find_end_city": ["minecraft:end/root"],
    "minecraft:end/elytra": ["minecraft:end/find_end_city"],
    "minecraft:end/levitate": ["minecraft:end/find_end_city"],
    # --- Nether dimension (entities/structures/ores exclusive to Nether) ---
    "minecraft:nether/root": ["minecraft:story/enter_the_nether"],
    "minecraft:nether/find_fortress": ["minecraft:nether/root"],
    "minecraft:nether/obtain_blaze_rod": ["minecraft:nether/find_fortress"],
    "minecraft:nether/find_bastion": ["minecraft:nether/root"],
    "minecraft:nether/loot_bastion": ["minecraft:nether/find_bastion"],
    "minecraft:nether/explore_nether": ["minecraft:nether/root"],
    "minecraft:nether/fast_travel": ["minecraft:nether/root"],
    "minecraft:nether/distract_piglin": ["minecraft:nether/root"],
    "minecraft:nether/obtain_ancient_debris": ["minecraft:nether/root"],
    "minecraft:nether/netherite_armor": ["minecraft:nether/root"],
    "minecraft:nether/ride_strider": ["minecraft:nether/root"],
    "minecraft:nether/ride_strider_in_overworld_lava": ["minecraft:nether/root"],
    "minecraft:nether/return_to_sender": ["minecraft:nether/root"],
    "minecraft:nether/uneasy_alliance": ["minecraft:nether/root"],
    "minecraft:nether/get_wither_skull": ["minecraft:nether/find_fortress"],
    "minecraft:nether/summon_wither": ["minecraft:nether/get_wither_skull"],
    "minecraft:nether/create_beacon": ["minecraft:nether/summon_wither"],
    "minecraft:nether/create_full_beacon": ["minecraft:nether/create_beacon"],
    "minecraft:nether/all_effects": ["minecraft:nether/all_potions", "minecraft:end/find_end_city"],
    # --- Cross-tab unskippable dimension prerequisites ---
    "minecraft:adventure/spyglass_at_ghast": ["minecraft:nether/root"],
    "minecraft:adventure/spyglass_at_dragon": ["minecraft:end/root"],
    "minecraft:adventure/kill_all_mobs": ["minecraft:nether/root", "minecraft:end/root"],
    "minecraft:adventure/trim_with_all_exclusive_armor_patterns": [
        "minecraft:nether/root",
        "minecraft:end/root",
    ],
    "minecraft:husbandry/obtain_netherite_hoe": ["minecraft:nether/root"],
    "minecraft:husbandry/froglights": ["minecraft:nether/root"],
    "minecraft:husbandry/balanced_diet": ["minecraft:end/root"],
}

# Known vanilla display edges that are legitimately skippable via survival shortcuts
KNOWN_SOFT_DISPLAY_EDGES: set[tuple[str, str]] = {
    ("minecraft:story/upgrade_tools", "minecraft:story/smelt_iron"),  # chest loot / iron golem
    ("minecraft:story/mine_stone", "minecraft:story/upgrade_tools"),  # village loot
    ("minecraft:story/iron_tools", "minecraft:story/mine_diamond"),  # buried treasure / chest
    ("minecraft:story/mine_diamond", "minecraft:story/shiny_gear"),  # villager trade / loot
    ("minecraft:story/lava_bucket", "minecraft:story/form_obsidian"),  # ruined portal / chest
    (
        "minecraft:story/form_obsidian",
        "minecraft:story/enter_the_nether",
    ),  # lava-cast portal skips obsidian item
    (
        "minecraft:story/enter_the_nether",
        "minecraft:story/follow_ender_eye",
    ),  # stronghold found directly
    (
        "minecraft:story/follow_ender_eye",
        "minecraft:story/enter_the_end",
    ),  # 12-eye seed or direct portal entry
    (
        "minecraft:nether/obtain_ancient_debris",
        "minecraft:nether/netherite_armor",
    ),  # bastion ingot/scrap loot
    (
        "minecraft:nether/obtain_blaze_rod",
        "minecraft:nether/brew_potion",
    ),  # igloo/witch/village brewing stand
}


def compute_reachable_frontier(graph: dict[str, Any], unlocked_ids: set[str]) -> list[str]:
    """Return sorted list of locked advancements whose hard prerequisites are all satisfied."""
    nodes = graph.get("nodes") or {}
    frontier: list[str] = []
    for aid, info in nodes.items():
        if aid in unlocked_ids:
            continue
        hard = info.get("hard_prereqs") or []
        if all(p in unlocked_ids for p in hard):
            frontier.append(aid)
    return sorted(frontier)


def extract_advancement_graph(client_jar: Path) -> dict[str, Any]:
    nodes: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(client_jar, "r") as zf:
        lang: dict[str, str] = {}
        if "assets/minecraft/lang/en_us.json" in zf.namelist():
            lang = json.loads(zf.read("assets/minecraft/lang/en_us.json").decode("utf-8"))

        for name in zf.namelist():
            if not (name.startswith("data/minecraft/advancement/") and name.endswith(".json")):
                continue
            if "/recipes/" in name:
                continue
            aid = "minecraft:" + name[len("data/minecraft/advancement/") : -5]
            raw = json.loads(zf.read(name).decode("utf-8"))
            disp = raw.get("display")
            if not disp:
                continue
            tab = aid.split(":", 1)[1].split("/", 1)[0]
            title_obj = disp.get("title") or {}
            title_key = title_obj.get("translate") if isinstance(title_obj, dict) else str(title_obj)
            title_en = lang.get(title_key, title_key) if isinstance(title_key, str) else str(title_obj)
            parent = raw.get("parent")
            criteria = sorted((raw.get("criteria") or {}).keys())
            nodes[aid] = {
                "id": aid,
                "tab": tab,
                "title_en": title_en,
                "frame": disp.get("frame", "task"),
                "hidden": bool(disp.get("hidden", False)),
                "announce_to_chat": bool(disp.get("announce_to_chat", True)),
                "display_parent": parent,
                "hard_prereqs": [],
                "soft_prereqs": [],
                "criteria_count": len(criteria),
                "criteria": criteria,
            }

    for aid, info in nodes.items():
        dp = info["display_parent"]
        hard = [p for p in HARD_PREREQ_OVERRIDES.get(aid, []) if p in nodes]
        soft: list[str] = []
        if dp and dp in nodes:
            if (dp, aid) in KNOWN_SOFT_DISPLAY_EDGES or dp not in hard:
                # Display ancestry alone does not establish a mechanical dependency.
                soft.append(dp)
        info["hard_prereqs"] = sorted(set(hard))
        info["soft_prereqs"] = sorted(set(soft) - set(hard))

    display_children: dict[str, list[str]] = collections.defaultdict(list)
    by_tab: dict[str, list[str]] = collections.defaultdict(list)
    for aid, info in nodes.items():
        if info["display_parent"]:
            display_children[info["display_parent"]].append(aid)
        by_tab[info["tab"]].append(aid)

    summary = {
        "total_advancements": len(nodes),
        "hard_edges_count": sum(len(n["hard_prereqs"]) for n in nodes.values()),
        "soft_edges_count": sum(len(n["soft_prereqs"]) for n in nodes.values()),
        "tabs": {
            tab: {
                "count": len(aids),
                "display_leaves": sum(1 for a in aids if len(display_children[a]) == 0),
                "tasks": sum(1 for a in aids if nodes[a]["frame"] == "task"),
                "goals": sum(1 for a in aids if nodes[a]["frame"] == "goal"),
                "challenges": sum(1 for a in aids if nodes[a]["frame"] == "challenge"),
            }
            for tab, aids in sorted(by_tab.items())
        },
    }
    return {"summary": summary, "nodes": nodes}


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Build GetHere 3-layer advancement dependency graph from client.jar"
    )
    ap.add_argument("--client-jar", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    g = extract_advancement_graph(Path(args.client_jar))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(g, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[advancement_graph] Wrote {out} | summary={json.dumps(g['summary'])}", flush=True)


if __name__ == "__main__":
    main()
