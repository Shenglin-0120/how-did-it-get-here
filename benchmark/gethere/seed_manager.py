#!/usr/bin/env python3
"""
seed_manager: Pre-generates frozen 100% vanilla Minecraft survival world
templates using the official vanilla server.jar (0 Mod, allowCommands=0,
exact seed, exact difficulty, keepInventory=false, optional reducedDebugInfo).
"""

from __future__ import annotations

import argparse
import gzip
import json
import shutil
import subprocess
import time
from pathlib import Path


def generate_seed_template(
    launch_meta_path: Path,
    seed: str,
    out_world_dir: Path,
    difficulty: str = "easy",
    keep_inventory: bool = False,
    reduced_debug_info: bool = False,
) -> Path:
    meta = json.loads(launch_meta_path.read_text(encoding="utf-8"))
    server_jar = meta.get("server_jar")
    java_bin = meta["java_bin"]
    if not server_jar or not Path(server_jar).exists():
        raise RuntimeError(f"server_jar missing in {launch_meta_path}")

    out_world_dir = out_world_dir.resolve()
    marker = out_world_dir / ".gethere_seed_meta.json"
    if marker.exists() and (out_world_dir / "level.dat").exists():
        print(f"[seed_manager] Using cached seed template: {out_world_dir}", flush=True)
        return out_world_dir
    if out_world_dir.exists():
        raise FileExistsError(f"Choose a new destination for the world template: {out_world_dir}")

    tmp_srv = out_world_dir.parent / f".tmp_srv_{out_world_dir.name}"
    tmp_srv.mkdir(parents=True, exist_ok=False)

    (tmp_srv / "eula.txt").write_text("eula=true\n", encoding="utf-8")
    (tmp_srv / "server.properties").write_text(
        "\n".join(
            [
                f"level-seed={seed}",
                f"difficulty={difficulty}",
                "gamemode=survival",
                "hardcore=false",
                "level-name=world",
                "enable-command-block=false",
                "online-mode=false",
                "server-ip=127.0.0.1",
                "server-port=0",
                "enable-status=false",
                "spawn-protection=0",
                "max-players=1",
                "view-distance=8",
                "simulation-distance=8",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        f"[seed_manager] Generating vanilla seed='{seed}' (MC {meta['version']}, diff={difficulty}, "
        f"keepInv={keep_inventory}, reducedDebug={reduced_debug_info})...",
        flush=True,
    )
    proc = subprocess.Popen(
        [java_bin, "-Xmx2G", "-Xms512M", "-jar", server_jar, "--nogui"],
        cwd=str(tmp_srv),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    ready = False
    t0 = time.monotonic()
    assert proc.stdout is not None and proc.stdin is not None
    for line in proc.stdout:
        if "Done (" in line and "For help" in line:
            ready = True
            break
        if time.monotonic() - t0 > 180:
            proc.kill()
            raise TimeoutError("Vanilla server seed generation timed out")

    if not ready:
        rc = proc.wait()
        raise RuntimeError(f"Vanilla server exited early (rc={rc}) before world generation finished")

    # Apply exact vanilla gamerules cleanly via server console before freezing
    cmds = [
        f"gamerule keepInventory {'true' if keep_inventory else 'false'}",
        f"gamerule reducedDebugInfo {'true' if reduced_debug_info else 'false'}",
        "time set 0",
        "weather clear",
        "save-all",
        "stop",
    ]
    for c in cmds:
        proc.stdin.write(c + "\n")
    proc.stdin.flush()

    proc.wait(timeout=60)
    gen_world = tmp_srv / "world"
    if not (gen_world / "level.dat").exists():
        raise RuntimeError("Generated world missing level.dat")

    # Lock DifficultyLocked=1b in level.dat so vanilla singleplayer Options cannot switch to Peaceful
    lvl_path = gen_world / "level.dat"
    raw_lvl = gzip.decompress(lvl_path.read_bytes())
    lock_pat = b"\x01\x00\x10DifficultyLocked\x00"
    lock_rep = b"\x01\x00\x10DifficultyLocked\x01"
    if lock_pat in raw_lvl:
        lvl_path.write_bytes(gzip.compress(raw_lvl.replace(lock_pat, lock_rep, 1)))
        print("[seed_manager] Locked DifficultyLocked=1 in level.dat", flush=True)

    gen_world.rename(out_world_dir)
    shutil.rmtree(tmp_srv, ignore_errors=True)

    marker.write_text(
        json.dumps(
            {
                "version": meta["version"],
                "seed": seed,
                "difficulty": difficulty,
                "keep_inventory": keep_inventory,
                "reduced_debug_info": reduced_debug_info,
                "allow_commands": False,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"[seed_manager] Frozen seed template ready: {out_world_dir}", flush=True)
    return out_world_dir


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate frozen 0-Mod vanilla seed template")
    ap.add_argument("--launch-meta", required=True)
    ap.add_argument("--seed", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--difficulty", default="easy", choices=["peaceful", "easy", "normal", "hard"])
    ap.add_argument("--keep-inventory", action="store_true")
    ap.add_argument("--reduced-debug-info", action="store_true")
    args = ap.parse_args()
    generate_seed_template(
        Path(args.launch_meta),
        args.seed,
        Path(args.out),
        difficulty=args.difficulty,
        keep_inventory=args.keep_inventory,
        reduced_debug_info=args.reduced_debug_info,
    )


if __name__ == "__main__":
    main()
