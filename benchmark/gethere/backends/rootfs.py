"""Trusted Ubuntu x86-64 development toolchain. Never share writable host inodes."""

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

KIT = Path(__file__).resolve().parents[2] / "sandbox_kit"
ARCH = "x86_64-linux-gnu"
RUST = Path("/opt/toolchain/rustup/toolchains/stable-x86_64-unknown-linux-gnu")
LIBDIRS = (Path("/lib") / ARCH, Path("/usr/lib") / ARCH)


def stage(root: Path):
    """Populate an empty, root-owned directory and return a fresh execve env."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir() or root.stat().st_uid != 0 or any(root.iterdir()):
        raise ValueError("Expected an empty, root-owned directory")
    root = root.resolve()
    elfs = []
    inodes = set()

    def directory(dst):
        if dst == root:
            return
        if dst.is_symlink():
            raise ValueError(f"Refusing to traverse a staged symlink: {dst}")
        if not dst.exists():
            directory(dst.parent)
            dst.mkdir()
            dst.chmod(0o755)

    def put(src, dst, follow=False):
        if src.is_symlink() and not follow:
            target = os.readlink(src)
            if not target.startswith(("/root/", "/home/", "/proc/", "/sys/", "/etc/")):
                dst.symlink_to(target)
            return
        if follow:
            src = src.resolve(strict=True)
            if not str(src).startswith(("/usr/bin/", "/bin/", "/usr/lib/", "/lib/", "/lib64/")):
                raise ValueError(f"Unexpected library or executable: {src}")
        st = src.lstat()
        if not stat.S_ISREG(st.st_mode):
            return
        mode = st.st_mode
        shutil.copyfile(src, dst)
        dst.chmod(0o555 if mode & 0o111 else 0o444)
        identity = st.st_dev, st.st_ino
        if identity not in inodes and (mode & 0o111 or ".so" in src.name):
            inodes.add(identity)
            with src.open("rb") as f:
                if f.read(4) == b"\x7fELF":
                    elfs.append(src)

    def tree(path):
        src = Path(path)
        if not src.is_dir() or not str(src.resolve()).startswith(("/usr/", "/opt/")):
            raise FileNotFoundError(src)
        for sub, dirs, files in os.walk(src, followlinks=False):
            here = Path(sub)
            dst = root / here.relative_to("/")
            directory(dst)
            for name in dirs[:]:
                if name in {"__pycache__", ".git", ".ssh", ".gnupg"}:
                    dirs.remove(name)
                elif (here / name).is_symlink():
                    dirs.remove(name)
                    put(here / name, dst / name)
            for name in files:
                if name not in {"credentials", "credentials.toml", ".netrc", ".env", ".pypirc"}:
                    put(here / name, dst / name)

    def file(src, dest=None):
        dst = root / Path(dest or src).relative_to("/")
        if not dst.exists() and not dst.is_symlink():
            directory(dst.parent)
            put(Path(src), dst, follow=True)

    for path in (
        "/opt/python",
        "/opt/venv",
        "/opt/toolchain/vendor",
        RUST,
        "/usr/include",
        f"/usr/lib/gcc/{ARCH}",
    ):
        tree(path)
    # Take both clients from this checkout, even if the image has an older SDK.
    kit = root / "opt/sandbox_kit"
    for name in (
        "SANDBOX_GUIDE.md",
        "python/gethere_client.py",
        "rust_template/src/main.rs",
        "rust_template/Cargo.toml",
    ):
        directory((kit / name).parent)
        put(KIT / name, kit / name)
    template = kit / "rust_template"
    lock = Path("/opt/sandbox_kit/rust_template/Cargo.lock")
    if lock.is_file():
        put(lock, template / "Cargo.lock")
    directory(template / ".cargo")
    (template / ".cargo/config.toml").write_text(
        '[net]\noffline=true\n[source.crates-io]\nreplace-with="vendor"\n'
        '[source.vendor]\ndirectory="/opt/toolchain/vendor"\n'
    )
    (template / ".cargo/config.toml").chmod(0o444)
    commands = (
        "timeout bash sh env cat cp ls mkdir rm mv touch printf test chmod ln pwd uname "
        "head tail wc sort grep sed find xargs sleep date cut tr basename dirname tee du stat "
        "readlink true false sha256sum gcc g++ cc c++ cpp as ld ld.bfd ar ranlib nm strip "
        "objcopy readelf make"
    )
    for cmd in commands.split():
        src = Path("/usr/bin") / cmd
        if not src.exists():
            src = Path("/bin") / cmd
        file(src, "/usr/bin/" + cmd)
    # Preserve the absolute paths used by shebangs and GNU linker scripts.
    (root / "bin").symlink_to("usr/bin")
    file("/lib64/ld-linux-x86-64.so.2")
    for libdir in LIBDIRS:
        for pattern in (
            "ld-linux*.so*",
            "ld-*.so",
            "*.o",
            "libc.so*",
            "libc_nonshared.a",
            "libm.so*",
            "libmvec*",
            "libdl.so*",
            "librt.so*",
            "libpthread*",
            "libgcc_s.so*",
            "libstdc++.so*",
            "libutil.so*",
            "libresolv.so*",
            "libseccomp.so*",
            "libnss_files.so*",
            "libz.so*",
            "libatomic.so*",
        ):
            for src in libdir.glob(pattern):
                if src.is_file():
                    file(src)
        if (libdir / "ldscripts").is_dir():
            tree(libdir / "ldscripts")

    # Resolve system SONAMEs without executing the binaries. Python wheels and
    # Rust keep their private libraries at the original paths inside /opt.
    seen = set()
    while elfs:
        chunk, elfs = elfs[:100], elfs[100:]
        report = subprocess.check_output(
            ["/usr/bin/readelf", "-W", "-d", *chunk], env={"LC_ALL": "C"}
        ).decode(errors="replace")
        for name in re.findall(r"\(NEEDED\).*?\[([^/\]]+)\]", report):
            if name in seen:
                continue
            seen.add(name)
            for libdir in LIBDIRS:
                if (libdir / name).is_file():
                    file(libdir / name)
                    break

    # rustup and the lld wrapper both need /proc/self/exe. Use the real
    # toolchain and system linker, leaving /proc absent for the whole test.
    wrapper = root / "usr/local/bin/rustc"
    directory(wrapper.parent)
    wrapper.write_text(f'#!/bin/sh\nexec {RUST}/bin/rustc -C link-arg=-fuse-ld=bfd "$@"\n')
    wrapper.chmod(0o555)
    return {
        "PATH": f"/usr/local/bin:/opt/venv/bin:/opt/python/bin:{RUST}/bin:/usr/bin:/bin",
        "HOME": "/workspace",
        "TMPDIR": "/tmp",
        "LANG": "C.UTF-8",
        "PYTHONPATH": "/opt/sandbox_kit/python",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "RUSTUP_TOOLCHAIN": RUST.name,
        "RUSTUP_HOME": "/opt/toolchain/rustup",
        "CARGO_HOME": "/tmp/cargo",
        "CARGO_NET_OFFLINE": "true",
        "RUSTC": f"{RUST}/bin/rustc",
        "RUSTDOC": f"{RUST}/bin/rustdoc",
        "RUSTFLAGS": f"--sysroot={RUST} -C link-arg=-fuse-ld=bfd",
        "LD_LIBRARY_PATH": f"/opt/python/lib:{RUST}/lib",
        "GETHERE_IPC_DIR": "/run/gethere/ipc",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
    }
