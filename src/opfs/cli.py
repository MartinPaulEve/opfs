"""opfs management CLI."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from opfs import config as _config
from opfs import resolver as _resolver
from opfs.registry import Registry, RegistryError


def _entry_to_auth(entry: dict) -> dict:
    auth: dict = {"mode": entry.get("auth", "desktop")}
    if entry.get("service_account_token_path"):
        auth["token_path"] = entry["service_account_token_path"]
    return auth


def _render(template: str, auth: dict) -> bytes:
    return _resolver.render(template, auth)


def _run_daemon(mountpoint: str, registry_path: str, cache_ttl: int) -> int:
    from opfs.daemon import run_mount

    return run_mount(mountpoint, registry_path, cache_ttl)


def _fusermount_unmount(mountpoint: str) -> int:
    return subprocess.run(
        ["fusermount", "-u", mountpoint], check=False
    ).returncode


def _is_mounted(mountpoint: str) -> bool:
    try:
        with open("/proc/mounts") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2 and parts[1] == mountpoint:
                    return True
    except OSError:
        return False
    return False


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="opfs")
    p.add_argument("--registry", default=None)
    p.add_argument("--config", default=None)

    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("add")
    a.add_argument("name")
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--template")
    g.add_argument("--template-file")
    a.add_argument(
        "--auth",
        default="desktop",
        choices=["desktop", "service-account"],
    )
    a.add_argument("--token-path", default=None)
    a.add_argument("--mode", default="0600")

    r = sub.add_parser("rm")
    r.add_argument("name")

    sub.add_parser("ls")

    sh = sub.add_parser("show")
    sh.add_argument("name")

    rd = sub.add_parser("render")
    rd.add_argument("name")

    m = sub.add_parser("mount")
    m.add_argument("--mountpoint", default=None)

    sub.add_parser("umount")
    sub.add_parser("status")

    return p


def _registry(args) -> Registry:
    return Registry(Path(args.registry) if args.registry else None)


def _config_path(args) -> Path | None:
    return Path(args.config) if args.config else None


def _cmd_add(args) -> int:
    if args.template is not None:
        template = args.template
    else:
        template = Path(args.template_file).read_text()
    try:
        _registry(args).add(
            args.name,
            template=template,
            auth=args.auth,
            token_path=args.token_path,
            mode=args.mode,
        )
    except RegistryError as e:
        print(f"opfs: {e}", file=sys.stderr)
        return 2
    return 0


def _cmd_rm(args) -> int:
    try:
        _registry(args).remove(args.name)
    except KeyError:
        print(
            f"opfs: no such entry: {args.name}",
            file=sys.stderr,
        )
        return 2
    return 0


def _cmd_ls(args) -> int:
    for name in _registry(args).list():
        print(name)
    return 0


def _cmd_show(args) -> int:
    try:
        entry = _registry(args).get(args.name)
    except KeyError:
        print(
            f"opfs: no such entry: {args.name}",
            file=sys.stderr,
        )
        return 2
    print(f"name:     {args.name}")
    print(f"auth:     {entry.get('auth', 'desktop')}")
    if entry.get("service_account_token_path"):
        print(f"token:    {entry['service_account_token_path']}")
    print(f"mode:     {entry.get('mode', '0600')}")
    print("template:")
    print(entry["template"])
    return 0


def _cmd_render(args) -> int:
    try:
        entry = _registry(args).get(args.name)
    except KeyError:
        print(
            f"opfs: no such entry: {args.name}",
            file=sys.stderr,
        )
        return 2
    auth = _entry_to_auth(entry)
    try:
        data = _render(entry["template"], auth)
    except _resolver.ResolveError as e:
        print(f"opfs: {e}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(data)
    sys.stdout.flush()
    return 0


def _cmd_mount(args) -> int:
    cfg_path = _config_path(args)
    cfg = _config.load(cfg_path)
    if args.mountpoint:
        cfg = _config.Config(
            mountpoint=Path(args.mountpoint),
            cache_ttl_seconds=cfg.cache_ttl_seconds,
        )
        _config.save(cfg, cfg_path)
    registry_path = str(_registry(args).path)
    return _run_daemon(
        str(cfg.mountpoint),
        registry_path,
        cfg.cache_ttl_seconds,
    )


def _cmd_umount(args) -> int:
    cfg = _config.load(_config_path(args))
    return _fusermount_unmount(str(cfg.mountpoint))


def _cmd_status(args) -> int:
    cfg = _config.load(_config_path(args))
    mp = str(cfg.mountpoint)
    if _is_mounted(mp):
        print(f"mounted at {mp}")
    else:
        print(f"not mounted (configured mountpoint: {mp})")
    return 0


_HANDLERS = {
    "add": _cmd_add,
    "rm": _cmd_rm,
    "ls": _cmd_ls,
    "show": _cmd_show,
    "render": _cmd_render,
    "mount": _cmd_mount,
    "umount": _cmd_umount,
    "status": _cmd_status,
}


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    return _HANDLERS[args.command](args)
