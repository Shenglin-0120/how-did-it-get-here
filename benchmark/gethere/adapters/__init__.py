"""GetHere adapter contract. Only operator-installed adapters may be registered."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Callable, Protocol

from .host import DEFAULT_MODELS, CLIAdapter, preflight_cli
from .smoke import SmokeAdapter

DEFAULT_AGENTS = ("codex", "dsh", "agy")  # Legacy manifests omit the explicit system list.


class Adapter(Protocol):
    model: str

    def prepare(self) -> None: ...
    def start(self, *, prompt: str, deadline_ns: int, budget_s: int) -> None: ...
    def poll(self) -> int | None: ...
    def events(self) -> list[dict]: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...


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
    if config.get("resume_mode", "fresh") != "fresh":
        raise NotImplementedError("Full resume requires preserved native CLI state")
    return _lookup(name)[0](config=config, stage=Path(stage), logs=Path(logs))


register_adapter("smoke", SmokeAdapter, lambda cfg: {"ok": True, "model": SmokeAdapter.model})
for name in DEFAULT_MODELS:
    register_adapter(name, partial(CLIAdapter, name), partial(preflight_cli, name))
