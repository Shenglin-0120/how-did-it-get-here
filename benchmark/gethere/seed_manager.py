"""Prepare unplayed vanilla worlds for local evaluation and engineering checks."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import re
import subprocess
import tempfile
import threading
from pathlib import Path

if __package__:
    from .world_data import check_world
else:
    from world_data import check_world

VERSION = "26.4.1"
MARKER = ".gethere_seed_meta.json"


def parse_seed(value: str) -> str:
    """Keep exact signed Java long values in paths, manifests and JSON previews."""
    if not re.fullmatch(r"[+-]?[0-9]{1,19}", value) or not -(2**63) <= int(value) < 2**63:
        raise ValueError("Expected a signed 64-bit decimal Minecraft seed")
    return str(int(value))


def _fingerprint(world: Path) -> str:
    digest = hashlib.sha256()
    for entry in sorted(world.rglob("*")):
        if entry.is_symlink() or not (entry.is_file() or entry.is_dir()):
            raise ValueError("Unexpected link or special file in seed template")
        if entry.is_dir() or entry == world / MARKER:
            continue
        digest.update(entry.relative_to(world).as_posix().encode() + b"\0")
        with entry.open("rb") as source:
            digest.update(hashlib.file_digest(source, "sha256").digest())
    return digest.hexdigest()


def _generate(meta, folder, seed, difficulty, keep_inventory, reduced_debug_info):
    properties = f"""level-seed={seed}
difficulty={difficulty}
gamemode=survival
hardcore=false
level-name=world
enable-command-block=false
online-mode=false
server-ip=127.0.0.1
server-port=0
enable-status=false
spawn-protection=0
max-players=1
view-distance=8
simulation-distance=8
"""
    (folder / "server.properties").write_text(properties, encoding="ascii")
    (folder / "eula.txt").write_text("eula=true\n", encoding="ascii")
    commands = [
        "gamerule minecraft:respawn_radius 0",
        f"gamerule minecraft:keep_inventory {str(keep_inventory).lower()}",
        f"gamerule minecraft:reduced_debug_info {str(reduced_debug_info).lower()}",
        "time set 0",
        "weather clear",
        "save-all flush",
        "stop",
    ]
    with subprocess.Popen(
        [meta["java_bin"], "-Xmx2G", "-Xms512M", "-jar", meta["server_jar"], "--nogui"],
        cwd=folder,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    ) as proc:
        # A silent JVM must time out too. Drain stdout through shutdown.
        timer = threading.Timer(240, proc.kill)
        timer.start()
        sent = False
        try:
            for line in proc.stdout:
                if not sent and "Done (" in line and "For help" in line:
                    proc.stdin.write("\n".join(commands) + "\n")
                    proc.stdin.flush()
                    sent = True
                if "<--[HERE]" in line or "Unknown or incomplete command" in line:
                    raise RuntimeError(f"World setup command failed: {line.strip()}")
            if proc.wait() or not sent:
                raise RuntimeError(f"World generation failed (server exit {proc.returncode})")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def generate_seed_template(
    launch_meta_path: Path,
    seed: str,
    out_world_dir: Path,
    difficulty: str = "easy",
    keep_inventory: bool = False,
    reduced_debug_info: bool = False,
) -> Path:
    seed = parse_seed(seed)
    if difficulty not in ("peaceful", "easy", "normal", "hard"):
        raise ValueError("Invalid difficulty")
    settings = dict(
        difficulty=difficulty, keep_inventory=keep_inventory, reduced_debug_info=reduced_debug_info
    )
    expected = dict(version=VERSION, seed=seed, respawn_radius=0, allow_commands=False, **settings)
    dest = out_world_dir
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Concurrent slots may request the same seed. Publish only a fully checked template.
    with (dest.parent / f".{dest.name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if dest.is_symlink():
            raise ValueError("A template must be a real directory")
        if dest.exists():
            marker = dest / MARKER
            if not marker.is_file() or marker.is_symlink():
                raise FileExistsError(f"Refusing to replace an existing world: {dest}")
            saved = json.loads(marker.read_bytes())
            if saved != dict(expected, sha256=_fingerprint(dest)):
                raise ValueError(f"Template contents or settings changed: {dest}")
            check_world(dest, seed, **settings)
            return dest

        meta = json.loads(launch_meta_path.read_bytes())
        if meta["version"] != VERSION or not Path(meta.get("server_jar") or "").is_file():
            raise ValueError(f"Expected a Minecraft {VERSION} server in {launch_meta_path}")
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".generate-") as tmp:
            stage = Path(tmp)
            _generate(meta, stage, seed, **settings)
            world = stage / "world"
            check_world(world, seed, **settings)
            record = dict(expected, sha256=_fingerprint(world))
            (world / MARKER).write_text(json.dumps(record, indent=2) + "\n", encoding="ascii")
            world.rename(dest)
    return dest


def local_template(
    base: Path, seed: str | None = None, *, launch_meta: Path | None = None
) -> Path:
    """With no seed use DEV42, always distinct from an explicit --seed 42."""
    meta = launch_meta or base / f"mc_cache/versions/{VERSION}/launch_meta.json"
    if seed is None:
        dest = base / "seeds/seed_42_easy"
        if (dest / "level.dat").is_file():
            return dest  # Existing DEV42 fixtures predate the local evaluation cache.
        return generate_seed_template(meta, "42", dest)
    seed = parse_seed(seed)
    return generate_seed_template(meta, seed, base / "seeds/custom" / seed)


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate a vanilla survival template")
    ap.add_argument("--launch-meta", required=True, type=Path)
    ap.add_argument("--seed", required=True, type=parse_seed)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--difficulty", default="easy", choices=["peaceful", "easy", "normal", "hard"])
    ap.add_argument("--keep-inventory", action="store_true")
    ap.add_argument("--reduced-debug-info", action="store_true")
    args = ap.parse_args()
    print(
        generate_seed_template(
            args.launch_meta,
            args.seed,
            args.out,
            difficulty=args.difficulty,
            keep_inventory=args.keep_inventory,
            reduced_debug_info=args.reduced_debug_info,
        )
    )


if __name__ == "__main__":
    main()
