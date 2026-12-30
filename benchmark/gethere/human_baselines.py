#!/usr/bin/env python3
"""
Fetch & cache human expert speedrun reference metrics from Speedrun.com and
PaceMan.gg with explicit methodological caveats (version, seed type, allowed
mods, timing basis IGT vs RTA, sample size, and submission/survivor bias).
"""

from __future__ import annotations

import argparse
import json
import math
import urllib.request
from pathlib import Path
from typing import Any

PACEMAN_LB_URL = (
    "https://paceman.gg/stats/api/getLeaderboard/?category={cat}&type=fastest&days=30&limit=100"
)
SRC_MC_RSG_URL = (
    "https://www.speedrun.com/api/v1/leaderboards/j1npme6p/category/mkeyl926"
    "?var-r8rg67rn=21d4zvp1&var-wl33kewl=4qye4731&top=200"
)


def _fetch_json(url: str, timeout: int = 20) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "GetHere-Benchmark/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _quantiles(vals: list[float]) -> dict[str, Any]:
    if not vals:
        return {"n": 0}
    s = sorted(vals)
    n = len(s)
    return {
        "n": n,
        "wr_best_s": round(s[0], 2),
        "p30_top70pct_beat_s": round(s[int(math.floor(0.30 * (n - 1)))], 2),
        "p50_median_s": round(s[n // 2], 2),
    }


def fetch_human_reference(out_path: Path) -> dict[str, Any]:
    res: dict[str, Any] = {
        "caveats": {
            "version_mismatch": "Speedrun.com RSG & PaceMan predominantly run Java 1.16.1, not latest vanilla versions.",
            "seed_type": "Random Seed Glitchless (RSG) involves heavy early resetting by humans.",
            "allowed_mods": "MCSR allows verified performance & reset mods (e.g. Sodium/Atum) unlike 0-Mod GetHere.",
            "timing_basis": "Speedrun.com ranks by In-Game Time (IGT); GetHere uses unified wall-clock budget.",
            "submission_bias": "Only completed or deep-split runs are submitted; P50/P70/WR reflect verified speedrunners, NOT average casual players.",
        },
        "speedrun_com_rsg": {},
        "paceman_splits": {},
    }

    try:
        src = _fetch_json(SRC_MC_RSG_URL)
        runs = (src.get("data") or {}).get("runs") or []
        igt_s = [
            float((r["run"]["times"] or {}).get("ingame_t") or r["run"]["times"]["primary_t"])
            for r in runs
            if r.get("run")
        ]
        res["speedrun_com_rsg"] = _quantiles(igt_s)
    except Exception as e:
        res["speedrun_com_rsg"] = {"error": str(e)}

    for cat in ("nether", "bastion", "fortress", "first_portal", "stronghold", "end", "finish"):
        try:
            data = _fetch_json(PACEMAN_LB_URL.format(cat=cat))
            if isinstance(data, list):
                # PaceMan fastest leaderboard values are typically milliseconds
                vals_s = [
                    float(x["value"]) / 1000.0 for x in data if isinstance(x, dict) and "value" in x
                ]
                res["paceman_splits"][cat] = _quantiles(vals_s)
        except Exception as e:
            res["paceman_splits"][cat] = {"error": str(e)}

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description="Cache human speedrun reference baselines")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    rep = fetch_human_reference(Path(args.out))
    print(json.dumps(rep, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
