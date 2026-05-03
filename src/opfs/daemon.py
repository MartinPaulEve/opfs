"""Foreground FUSE daemon entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from fuse import FUSE

from opfs import config as _config
from opfs.fuse import OpFS
from opfs.registry import Registry
from opfs.resolver import CachingResolver


def run_mount(
    mountpoint: str,
    registry_path: str | None,
    cache_ttl: int,
    *,
    allow_root: bool = True,
    allow_other: bool = False,
) -> int:
    Path(mountpoint).mkdir(parents=True, exist_ok=True)
    registry = Registry(Path(registry_path) if registry_path else None)
    cache = CachingResolver(ttl_seconds=cache_ttl)
    fs = OpFS(registry, cache.resolve)
    FUSE(
        fs,
        mountpoint,
        foreground=True,
        nothreads=True,
        allow_other=allow_other,
        allow_root=allow_root,
        default_permissions=True,
        ro=True,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="opfs-daemon")
    parser.add_argument("--mountpoint", default=None)
    parser.add_argument("--registry", default=None)
    parser.add_argument("--config", default=None)
    args = parser.parse_args(argv)

    cfg = _config.load(Path(args.config) if args.config else None)
    mountpoint = args.mountpoint or str(cfg.mountpoint)
    try:
        return run_mount(
            mountpoint,
            args.registry,
            cfg.cache_ttl_seconds,
            allow_root=cfg.allow_root,
            allow_other=cfg.allow_other,
        )
    except RuntimeError as e:
        print(f"opfs-daemon: {e}", file=sys.stderr)
        return 1
