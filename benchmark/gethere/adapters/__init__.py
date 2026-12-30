"""GetHere adapter contract. Only operator-installed adapters may be registered."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Protocol


class Adapter(Protocol):
    model: str

    def prepare(self) -> None: ...
    def start(self, *, prompt: str, deadline_ns: int, budget_s: int) -> None: ...
    def poll(self) -> int | None: ...
    def events(self) -> list[dict]: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...
    def checkpoint(self) -> dict: ...
    def restore(self, checkpoint: dict) -> None: ...


class FreshOnly:
    """Cold restart with the runtime-restored game and offline workspace."""

    supports_full_resume = False

    def checkpoint(self) -> dict:
        return {"mode": "fresh", "native_session": False}

    def restore(self, checkpoint: dict) -> None:
        if checkpoint.get("mode") != "fresh" or checkpoint.get("native_session"):
            raise NotImplementedError(
                "Native CLI state was not saved. Use an explicit fresh continuation."
            )


_factories: dict[str, tuple[Callable[..., Adapter], Callable[[dict], dict]]] = {}


def register_adapter(
    name: str, factory: Callable[..., Adapter], preflight: Callable[[dict], dict] | None = None
) -> None:
    if not name.isidentifier() or name in _factories:
        raise ValueError("Invalid or duplicate adapter name")
    _factories[name] = (factory, preflight or (lambda config: {"registered": True}))


def _lookup(name: str):
    if name not in _factories:
        raise ValueError(f"Unknown adapter: {name}")
    return _factories[name]


def preflight(name: str, config: dict | None = None) -> dict:
    return _lookup(name)[1](dict(config or {}))


def create_adapter(name: str, *, config: dict, stage: Path, logs: Path) -> Adapter:
    config = dict(config)
    if config.get("resume_mode") == "full" and name in ("codex", "dsh", "agy", "smoke"):
        raise NotImplementedError("Full resume requires preserved native CLI state")
    return _lookup(name)[0](config=config, stage=Path(stage), logs=Path(logs))


def _register_builtins() -> None:
    from functools import partial

    from .smoke import SmokeAdapter

    register_adapter("smoke", SmokeAdapter, lambda cfg: {"ok": True, "model": SmokeAdapter.model})

    def native(name, **kwargs):
        from .host import CLIAdapter

        return CLIAdapter(name, **kwargs)

    def check(name, config):
        from .host import preflight_cli

        return preflight_cli(name, config)

    for name in ("codex", "agy", "dsh"):
        register_adapter(name, partial(native, name), partial(check, name))


_register_builtins()
