#!/usr/bin/env python3
"""
Official Vanilla Minecraft Java Edition Downloader (0-Mod).
Fetches any official release (e.g. 26.4.1, 1.21.11, 1.21.1) directly from
Mojang's piston-meta manifest along with:
  - Client JAR + SHA-1 verification
  - All Linux x64 libraries & natives
  - Full asset index & objects (including stereo .ogg sounds)
  - Matching official Mojang Java Runtime (JDK 25 for 26.x, JDK 21 for 1.21.x)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import stat
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

VERSION_MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
JAVA_MANIFEST_URL = (
    "https://launchermeta.mojang.com/v1/products/java-runtime/"
    "2ec0cc96c44e5a76b9c8b7c39df7210883d12871/all.json"
)


def _fetch_json(url: str, timeout: int = 30) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "GetHere-Benchmark/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1 << 16)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _download_one(
    url: str, dst: Path, expected_sha1: str | None = None, executable: bool = False
) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        if not expected_sha1 or _sha1_file(dst) == expected_sha1:
            if executable:
                dst.chmod(dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            return dst
    tmp = dst.with_suffix(dst.suffix + ".part")
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "GetHere-Benchmark/0.1"})
            with urllib.request.urlopen(req, timeout=60) as r, tmp.open("wb") as out:
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    out.write(chunk)
            if expected_sha1 and _sha1_file(tmp) != expected_sha1:
                raise ValueError(f"SHA1 mismatch for {url}")
            tmp.replace(dst)
            if executable:
                dst.chmod(dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            return dst
        except Exception as e:
            if attempt == 3:
                raise RuntimeError(f"Failed downloading {url}: {e}") from e
    return dst


def _rule_allows_linux(rules: list[dict[str, Any]] | None) -> bool:
    if not rules:
        return True
    allowed = False
    for rule in rules:
        os_req = rule.get("os")
        matched = True
        if os_req:
            name = os_req.get("name")
            arch = os_req.get("arch")
            if name and name != "linux":
                matched = False
            if arch and arch not in ("x86_64", "amd64"):
                matched = False
        if matched:
            allowed = rule.get("action") == "allow"
    return allowed


def download_java_runtime(component: str, cache_dir: Path, workers: int = 16) -> Path:
    rt_root = cache_dir / "java" / component
    java_bin = rt_root / "bin" / "java"
    done_marker = rt_root / ".complete"
    if done_marker.exists() and java_bin.exists():
        return java_bin

    print(
        f"[mc_downloader] Fetching official Mojang Java runtime '{component}' (linux x64)...",
        flush=True,
    )
    all_j = _fetch_json(JAVA_MANIFEST_URL)
    linux_map = all_j.get("linux") or {}
    entries = linux_map.get(component) or []
    if not entries:
        raise RuntimeError(f"Java runtime component '{component}' not found for linux x64")
    manifest_url = entries[0]["manifest"]["url"]
    manifest = _fetch_json(manifest_url)
    files = manifest.get("files") or {}

    tasks = []
    links = []
    for rel, meta in files.items():
        target = rt_root / rel
        ftype = meta.get("type")
        if ftype == "directory":
            target.mkdir(parents=True, exist_ok=True)
        elif ftype == "link":
            links.append((target, meta["target"]))
        elif ftype == "file":
            raw = meta["downloads"]["raw"]
            tasks.append((raw["url"], target, raw.get("sha1"), bool(meta.get("executable"))))

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_download_one, u, p, s, exe) for (u, p, s, exe) in tasks]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()

    for target, link_to in links:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink() or target.exists():
            target.unlink()
        target.symlink_to(link_to)

    done_marker.write_text("ok\n", encoding="utf-8")
    print(f"[mc_downloader] Java runtime ready: {java_bin}", flush=True)
    return java_bin


def download_minecraft(version: str, cache_dir: Path, workers: int = 16) -> dict[str, Any]:
    cache_dir = cache_dir.resolve()
    manifest = _fetch_json(VERSION_MANIFEST_URL)
    if version == "latest":
        version = manifest["latest"]["release"]

    entry = next((v for v in manifest["versions"] if v["id"] == version), None)
    if not entry:
        raise RuntimeError(f"Minecraft version '{version}' not found in Mojang manifest")

    ver_dir = cache_dir / "versions" / version
    ver_dir.mkdir(parents=True, exist_ok=True)
    ver_json_path = ver_dir / f"{version}.json"
    ver_json = _fetch_json(entry["url"])
    ver_json_path.write_text(json.dumps(ver_json, indent=2), encoding="utf-8")

    # 1. Java runtime
    jv = ver_json.get("javaVersion") or {"component": "java-runtime-delta", "majorVersion": 21}
    java_bin = download_java_runtime(jv["component"], cache_dir, workers=workers)

    # 2. Client JAR & Official Server JAR (server.jar used strictly offline to pre-generate frozen seed templates)
    client_dl = ver_json["downloads"]["client"]
    client_jar = ver_dir / "client.jar"
    print(f"[mc_downloader] Downloading MC {version} client.jar...", flush=True)
    _download_one(client_dl["url"], client_jar, client_dl.get("sha1"))

    server_jar = ver_dir / "server.jar"
    server_dl = (ver_json.get("downloads") or {}).get("server")
    if server_dl:
        print(f"[mc_downloader] Downloading MC {version} server.jar...", flush=True)
        _download_one(server_dl["url"], server_jar, server_dl.get("sha1"))

    # 3. Libraries & Linux natives
    libs_dir = cache_dir / "libraries"
    natives_dir = ver_dir / "natives"
    natives_dir.mkdir(parents=True, exist_ok=True)

    lib_tasks: list[tuple[str, Path, str | None]] = []
    classpath_entries: list[Path] = []
    native_jars: list[Path] = []

    for lib in ver_json.get("libraries", []):
        if not _rule_allows_linux(lib.get("rules")):
            continue
        name = lib.get("name", "")
        # Skip non-x86_64 native jars when present in modern versions
        if ":natives-" in name and not (
            name.endswith(":natives-linux") or name.endswith(":natives-linux-x86_64")
        ):
            continue
        dls = lib.get("downloads") or {}
        art = dls.get("artifact")
        if art:
            p = libs_dir / art["path"]
            lib_tasks.append((art["url"], p, art.get("sha1")))
            classpath_entries.append(p)
            if ":natives-" in name:
                native_jars.append(p)
        classifiers = dls.get("classifiers") or {}
        nat_key = (lib.get("natives") or {}).get("linux")
        if nat_key and nat_key in classifiers:
            nc = classifiers[nat_key]
            np = libs_dir / nc["path"]
            lib_tasks.append((nc["url"], np, nc.get("sha1")))
            native_jars.append(np)

    print(f"[mc_downloader] Syncing {len(lib_tasks)} libraries...", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_download_one, u, p, s) for (u, p, s) in lib_tasks]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()

    # Extract native .so files
    for nj in native_jars:
        if not nj.exists():
            continue
        with zipfile.ZipFile(nj, "r") as zf:
            for member in zf.namelist():
                if member.endswith(".so") or ".so." in member:
                    out_so = natives_dir / os.path.basename(member)
                    if not out_so.exists():
                        out_so.write_bytes(zf.read(member))

    classpath_entries.append(client_jar)

    # 4. Assets (textures, language files, AND all stereo .ogg sound files!)
    assets_dir = cache_dir / "assets"
    ai = ver_json["assetIndex"]
    ai_id = ai["id"]
    ai_path = assets_dir / "indexes" / f"{ai_id}.json"
    _download_one(ai["url"], ai_path, ai.get("sha1"))
    asset_index = json.loads(ai_path.read_text(encoding="utf-8"))
    objs = asset_index.get("objects") or {}

    asset_tasks = []
    for _name, meta in objs.items():
        h = meta["hash"]
        sub = h[:2]
        dst = assets_dir / "objects" / sub / h
        if not dst.exists():
            url = f"https://resources.download.minecraft.net/{sub}/{h}"
            asset_tasks.append((url, dst, h))

    if asset_tasks:
        print(
            f"[mc_downloader] Downloading {len(asset_tasks)} missing asset objects (incl. sounds)...",
            flush=True,
        )
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_download_one, u, p, s) for (u, p, s) in asset_tasks]
            done = 0
            for fut in concurrent.futures.as_completed(futs):
                fut.result()
                done += 1
                if done % 500 == 0 or done == len(asset_tasks):
                    print(f"  assets: {done}/{len(asset_tasks)}", flush=True)
    else:
        print(f"[mc_downloader] All {len(objs)} asset objects already cached.", flush=True)

    meta_out = {
        "version": version,
        "java_component": jv["component"],
        "java_major": jv.get("majorVersion"),
        "java_bin": str(java_bin),
        "main_class": ver_json["mainClass"],
        "client_jar": str(client_jar),
        "server_jar": str(server_jar) if server_jar.exists() else "",
        "natives_dir": str(natives_dir),
        "assets_dir": str(assets_dir),
        "asset_index": ai_id,
        "classpath": ":".join(str(p) for p in classpath_entries),
    }
    (ver_dir / "launch_meta.json").write_text(json.dumps(meta_out, indent=2), encoding="utf-8")
    print(f"[mc_downloader] READY MC {version} -> {ver_dir / 'launch_meta.json'}", flush=True)
    return meta_out


def main() -> None:
    ap = argparse.ArgumentParser(description="Download official vanilla Minecraft + Mojang JRE")
    ap.add_argument("--version", default="latest", help="MC version ID (e.g. 26.4.1, 1.21.11, latest)")
    ap.add_argument("--cache-dir", required=True, help="Directory to store cached MC files & JRE")
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()
    download_minecraft(args.version, Path(args.cache_dir), workers=args.workers)


if __name__ == "__main__":
    main()
