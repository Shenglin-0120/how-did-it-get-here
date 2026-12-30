"""Export final saves and restore isolated, fresh-context continuations.

Only host-owned, settled runs are eligible.  No model credentials, raw IPC,
session locks, process memory, or live application state enter this bundle.
Keep the manifest digest with the parent run as its external integrity anchor.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import uuid
import zipfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

FORMAT = "gethere-checkpoint-v1"
CLIENT_FILES = ("options.txt", "debug-profile.json")
ARCHIVE = "payload.zip"


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _directory(path: Path) -> Path:
    _check(stat.S_ISDIR(path.lstat().st_mode), f"Expected directory without symlink: {path}")
    return path


def _file(path: Path, *, workspace: bool = False) -> Path:
    info = path.lstat()
    _check(
        stat.S_ISREG(info.st_mode) and (workspace or info.st_nlink == 1),
        f"Refusing links and special files: {path}",
    )
    return path


def _json(path: Path) -> dict[str, Any]:
    value = json.loads(_file(path).read_bytes())
    _check(isinstance(value, dict), f"Expected object: {path}")
    return value


def _encode(data: dict[str, Any]) -> bytes:
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode()


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with _file(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _completed(stored: dict) -> set[str]:
    return {
        key
        for key, ev in stored.items()
        if isinstance(ev, dict) and ev.get("done") and not key.startswith("minecraft:recipes/")
    }


def _tree(folder: Path, prefix: str) -> Iterator[tuple[str, Path]]:
    yield prefix + "/", _directory(folder)
    for p in sorted(folder.iterdir()):
        name = prefix + "/" + p.name
        if name == "world/session.lock":
            continue
        if stat.S_ISDIR(p.lstat().st_mode):
            yield from _tree(p, name)
        else:
            yield name, _file(p, workspace=prefix.split("/", 1)[0] == "workspace")


def _member(name: str) -> None:
    parts = name.removesuffix("/").split("/")
    _check(
        all(p not in ("", ".", "..") for p in parts) and "\\" not in name and "\x00" not in name,
        f"Unsafe checkpoint path: {name!r}",
    )
    _check(
        (parts[0] in ("workspace", "world") and (len(parts) > 1 or name.endswith("/")))
        or name in {"game/" + f for f in CLIENT_FILES}
        or name == "game/",
        f"Unexpected checkpoint file: {name!r}",
    )
    _check(name != "world/session.lock", "Lock file in checkpoint")


def _pack(path: Path, world: Path, work: Path, game: Path) -> int:
    # Cargo can create binary aliases via hard links. Copy them as separate
    # files only if every link belongs to this stopped sandbox's workspace.
    links = Counter()
    for name, src in _tree(work, "workspace"):
        if not name.endswith("/"):
            st = src.lstat()
            if st.st_nlink > 1:
                links[st.st_dev, st.st_ino] += 1

    def entries():
        yield from _tree(world, "world")
        yield from _tree(work, "workspace")
        yield "game/", game
        for name in CLIENT_FILES:
            src = game / name
            if name == "options.txt" or os.path.lexists(src):
                yield "game/" + name, _file(src)

    count = 0
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for name, src in entries():
            _member(name)
            if name.endswith("/"):
                zf.writestr(name, b"")
                continue
            # The sandbox must already be stopped. Never read a link or a device.
            before = _file(src, workspace=name.startswith("workspace/")).lstat()
            if before.st_nlink != 1:
                _check(
                    links[before.st_dev, before.st_ino] == before.st_nlink,
                    "Workspace hard link has an external alias",
                )
            fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as reader:
                _check(os.path.samestat(before, os.fstat(fd)), f"File changed: {src}")
                info = zipfile.ZipInfo(name)
                info.external_attr = (stat.S_IFREG | 0o600 | (before.st_mode & 0o100)) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                info.file_size = before.st_size
                with zf.open(info, "w") as target:
                    shutil.copyfileobj(reader, target, length=1024 * 1024)
                after = os.fstat(fd)
                _check(
                    (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
                    f"Checkpoint needs a quiescent workspace: {src}",
                )
            count += 1
    return count


def _baseline(world: Path, summary: dict, prior: dict, meta: dict) -> dict:
    players = _directory(world / "players")
    pdata = _directory(players / "data")
    records = list(pdata.glob("*.dat"))
    _check(len(records) == 1, "Expected a single saved offline player")
    player = str(uuid.UUID(_file(records[0]).stem))
    _check(not prior or prior["player_uuid"] == player, "Player changed across continuation")
    # Vanilla may not have written an advancement file at all for a new player.
    adv = players / "advancements"
    stored = {}
    if os.path.lexists(adv):
        recorded = {f.name for f in _directory(adv).glob("*.json")}
        _check(recorded <= {player + ".json"}, "Player/advancement mismatch")
        if recorded:
            stored = _json(adv / (player + ".json"))
    done = _completed(stored)
    _check(set(summary.get("after_deadline", {})) <= done, "Missing late unlocks in save")

    # Every previously completed ID is excluded on restart. A late unlock in
    # the saved world must never become a credited event in a later segment.
    offset = prior.get("offset_ms", 0)
    _check(summary.get("offset_ms", 0) == offset, "Wrong parent clock in judge summary")
    _check(meta["elapsed_ms"] == offset + summary["wall_ms"], "Incorrect cumulative time")
    _check(
        summary.get("cumulative_wall_ms", meta["elapsed_ms"]) == meta["elapsed_ms"],
        "Cumulative time drift",
    )
    _check(set(prior.get("completed_ids", ())) <= done, "Lost parent progress")
    history = dict(prior.get("inherited_advancements", {}))
    for aid, event in summary["verified_advancements"].items():
        _check(aid in done and aid not in history, f"Unexpected verified event {aid}")
        history[aid] = {
            "attempt_id": meta["attempt_id"],
            "wall_ms": event["wall_ms"],
            "elapsed_ms": offset + event["wall_ms"],
            "source": event.get("source"),
        }
    return {
        "parent_attempt_id": meta["attempt_id"],
        "offset_ms": meta["elapsed_ms"],
        "player_name": "GetHereAgent",
        "player_uuid": player,
        "completed_ids": sorted(done),
        "inherited_advancements": history,
        "stats": summary.get("cumulative_stats", summary.get("stats", {})),
    }


def create_checkpoint(run_dir: Path, dest: Path, *, metadata: dict) -> dict:
    """Atomically snapshot a finished dedicated-server run. Pass {} for old runs."""
    run = _directory(Path(run_dir))
    dest = Path(dest)
    _check(not os.path.lexists(dest), "Checkpoint already exists")
    ws = _directory(run / "agent_workspace")
    state = _directory(run / "world_state")
    world = _directory(_directory(state / "dedicated_server") / "world")
    game = _directory(state / "game")
    _file(world / "level.dat")
    _check(
        not any(dest.resolve().is_relative_to(p.resolve()) for p in (state, ws)),
        "Destination overlaps source data",
    )
    summary = _json(_directory(state / "telemetry") / "judge_summary.json")
    _check(
        summary.get("finalized") is True and summary.get("integrity_ok") is True,
        "A checkpoint requires a finalized, integrity-checked save",
    )
    prior = (
        _json(_directory(run / "resume") / "baseline.json") if os.path.lexists(run / "resume") else {}
    )
    if not metadata:
        status = _json(run / "status.json") if os.path.lexists(run / "status.json") else {}
        targets = summary.get("target_advancements", [])
        harness = str(status.get("harness") or "").split()
        # Legacy ledgers use "harness": "agy 1.6.4" or "dsh 0.4.0-rc.1".
        # The model identifier is never itself an adapter name.
        metadata = {
            "attempt_id": run.name,
            "trial_id": status.get("trial_id", run.name),
            "world_id": status.get("world_id") or status.get("seed_id") or "unknown",
            "agent": status.get("agent") or (harness[0] if harness else "unknown"),
            "model": status.get("model", "unknown"),
            "native_session": False,
            "outcome": status.get("phase", "unknown"),
            "target": targets[0] if len(targets) == 1 else None,
            "elapsed_ms": prior.get("offset_ms", 0) + summary["wall_ms"],
        }
    baseline = _baseline(world, summary, prior, metadata)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".checkpoint-", dir=dest.parent) as temp:
        stage = Path(temp)
        count = _pack(stage / ARCHIVE, world, ws, game)
        manifest = {
            "format": FORMAT,
            "metadata": metadata,
            "baseline": baseline,
            "payload_sha256": _hash_file(stage / ARCHIVE),
            "file_count": count,
            "resume_modes": ["fresh"],
        }
        raw = _encode(manifest)
        (stage / "manifest.json").write_bytes(raw)
        (stage / "manifest.sha256").write_text(hashlib.sha256(raw).hexdigest() + "\n")
        _check(not os.path.lexists(dest), "Checkpoint already exists")
        stage.rename(dest)
    return manifest


def _inspect(dest: Path, expected_sha256: str | None) -> dict:
    folder = _directory(Path(dest))
    raw = _file(folder / "manifest.json").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    _check(digest == _file(folder / "manifest.sha256").read_text().strip(), "Modified manifest")
    _check(expected_sha256 is None or digest == expected_sha256, "Unexpected checkpoint identity")
    manifest = json.loads(raw)
    _check(manifest["format"] == FORMAT, "Unsupported checkpoint format")
    baseline = manifest["baseline"]
    _check(
        type(baseline["offset_ms"]) is int
        and baseline["offset_ms"] >= 0
        and manifest["metadata"]["elapsed_ms"] == baseline["offset_ms"],
        "Offset mismatch",
    )
    _check(
        str(uuid.UUID(baseline["player_uuid"])) == baseline["player_uuid"]
        and baseline["player_name"] == "GetHereAgent",
        "Invalid player identity",
    )
    _check(
        set(baseline["inherited_advancements"]) <= set(baseline["completed_ids"]),
        "Inconsistent history",
    )
    _check(_hash_file(folder / ARCHIVE) == manifest["payload_sha256"], "Modified checkpoint payload")
    return manifest


def _unpack(dest: Path, manifest: dict, stage: Path | None) -> None:
    seen = set()
    count = 0
    player = manifest["baseline"]["player_uuid"]
    player_file = f"world/players/data/{player}.dat"
    adv_file = f"world/players/advancements/{player}.json"
    with zipfile.ZipFile(dest / ARCHIVE) as zf:
        if stage:
            total = sum(item.file_size for item in zf.infolist())
            _check(total <= shutil.disk_usage(stage).free, "Not enough space to restore checkpoint")
        for info in zf.infolist():
            name = info.filename
            _member(name)
            _check(info.orig_filename == name and name not in seen, "Ambiguous archive member")
            seen.add(name)
            mode = info.external_attr >> 16
            expected = stat.S_IFDIR if info.is_dir() else stat.S_IFREG
            _check(stat.S_IFMT(mode) == expected, "Unsupported archive member type")
            if info.is_dir():
                if stage:
                    (stage / name).mkdir(mode=0o700)
                continue
            if name.startswith("world/players/data/") and name.endswith(".dat"):
                _check(name == player_file, "Unexpected player data")
            if name.startswith("world/players/advancements/") and name.endswith(".json"):
                _check(name == adv_file, "Unexpected player advancements")
            count += 1
            with zf.open(info) as src:
                if stage:
                    with (stage / name).open("xb") as dst:
                        shutil.copyfileobj(src, dst, length=1024 * 1024)
                    (stage / name).chmod(0o600 | (mode & 0o100))
                else:
                    # Reading to EOF verifies each CRC, including on a portable copy.
                    while src.read(1024 * 1024):
                        pass
        done = _completed(json.loads(zf.read(adv_file))) if adv_file in seen else set()
        _check(done == set(manifest["baseline"]["completed_ids"]), "Checkpoint progress mismatch")
    _check(
        {"world/level.dat", "workspace/", "game/options.txt", player_file} <= seen,
        "Incomplete checkpoint",
    )
    _check(count == manifest["file_count"], "Checkpoint file count mismatch")


def verify_checkpoint(dest: Path, *, expected_sha256: str | None = None) -> dict:
    """Verify hashes, member names, player and CRCs without extracting."""
    manifest = _inspect(dest, expected_sha256)
    _unpack(Path(dest), manifest, None)
    return manifest


def restore_checkpoint(
    dest: Path, run_dir: Path, *, mode: str = "fresh", expected_sha256: str | None = None
) -> dict:
    """Prepare a child run. No game, model or daemon is started here."""
    _check(mode == "fresh", "Full resume unavailable: checkpoint contains no native CLI session")
    manifest = _inspect(dest, expected_sha256)
    run = Path(run_dir)
    _check(not run.is_symlink(), "Run directory cannot be a symlink")
    _check(not run.resolve().is_relative_to(Path(dest).resolve()), "Cannot restore inside a checkpoint")
    _check(
        not any(os.path.lexists(run / p) for p in ("resume", "agent_workspace", "world_state")),
        "Restore requires an unused child run",
    )
    run.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=run.parent) as temp:
        stage = Path(temp)
        resume = stage / "resume"
        resume.mkdir(mode=0o700)
        _unpack(Path(dest), manifest, resume)
        (resume / "baseline.json").write_bytes(_encode(manifest["baseline"]))
        ws = stage / "agent_workspace"
        (resume / "workspace").rename(ws)
        if os.geteuid() == 0:
            for f in ws.rglob("*"):
                os.chown(f, 10001, 10001, follow_symlinks=False)
            os.chown(ws, 10001, 10001)
        if not run.exists():
            stage.rename(run)
        else:
            resume.rename(run / "resume")
            try:
                ws.rename(run / "agent_workspace")
            except BaseException:
                (run / "resume").rename(resume)
                raise
    return manifest
