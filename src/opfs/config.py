"""Read/write the user-level opfs config file."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "opfs" / "config.toml"
DEFAULT_MOUNTPOINT = Path.home() / ".opfs"
DEFAULT_CACHE_TTL_SECONDS = 15
DEFAULT_ALLOW_ROOT = True
DEFAULT_ALLOW_OTHER = False


@dataclass
class Config:
    mountpoint: Path
    cache_ttl_seconds: int
    allow_root: bool = DEFAULT_ALLOW_ROOT
    allow_other: bool = DEFAULT_ALLOW_OTHER


def _expand(p: str) -> Path:
    return Path(os.path.expanduser(p))


def load(path: Path | None = None) -> Config:
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not path.exists():
        return Config(
            mountpoint=DEFAULT_MOUNTPOINT,
            cache_ttl_seconds=DEFAULT_CACHE_TTL_SECONDS,
        )
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    mountpoint = data.get("mountpoint")
    return Config(
        mountpoint=_expand(mountpoint) if mountpoint else DEFAULT_MOUNTPOINT,
        cache_ttl_seconds=int(
            data.get("cache_ttl_seconds", DEFAULT_CACHE_TTL_SECONDS)
        ),
        allow_root=bool(data.get("allow_root", DEFAULT_ALLOW_ROOT)),
        allow_other=bool(data.get("allow_other", DEFAULT_ALLOW_OTHER)),
    )


def save(config: Config, path: Path | None = None) -> None:
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (
        f'mountpoint = "{config.mountpoint}"\n'
        f"cache_ttl_seconds = {int(config.cache_ttl_seconds)}\n"
        f"allow_root = {str(bool(config.allow_root)).lower()}\n"
        f"allow_other = {str(bool(config.allow_other)).lower()}\n"
    )
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(body)
    os.replace(tmp, path)
