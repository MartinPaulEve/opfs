"""opfs management CLI."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from opfs import config as _config
from opfs import resolver as _resolver
from opfs.registry import Registry, RegistryError

SERVICE_UNIT_NAME = "opfs.service"


def _entry_to_auth(entry: dict) -> dict:
    auth: dict = {"mode": entry.get("auth", "desktop")}
    if entry.get("service_account_token_path"):
        auth["token_path"] = entry["service_account_token_path"]
    return auth


def _render(template: str, auth: dict) -> bytes:
    return _resolver.render(template, auth)


def _run_daemon(
    mountpoint: str,
    registry_path: str,
    cache_ttl: int,
    *,
    allow_root: bool = True,
    allow_other: bool = False,
) -> int:
    from opfs.daemon import run_mount

    return run_mount(
        mountpoint,
        registry_path,
        cache_ttl,
        allow_root=allow_root,
        allow_other=allow_other,
    )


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


def _systemd_user_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "systemd" / "user"


def _systemctl(*args: str) -> int:
    return subprocess.run(
        ["systemctl", "--user", *args], check=False
    ).returncode


def _build_unit_body() -> str:
    daemon_bin = shutil.which("opfs-daemon") or str(
        Path(sys.executable).parent / "opfs-daemon"
    )
    return (
        "[Unit]\n"
        "Description=opfs (1Password-backed FUSE filesystem)\n"
        "After=default.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"ExecStart={daemon_bin}\n"
        "Restart=on-failure\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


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

    e = sub.add_parser("edit")
    e.add_argument("name")
    eg = e.add_mutually_exclusive_group()
    eg.add_argument("--template")
    eg.add_argument("--template-file")
    e.add_argument(
        "--auth",
        default=None,
        choices=["desktop", "service-account"],
    )
    e.add_argument("--token-path", default=None)
    e.add_argument("--mode", default=None)

    svc = sub.add_parser("service")
    svc_sub = svc.add_subparsers(dest="service_command", required=True)
    for action in (
        "install",
        "uninstall",
        "start",
        "stop",
        "enable",
        "disable",
        "status",
    ):
        svc_sub.add_parser(action)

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
            allow_root=cfg.allow_root,
            allow_other=cfg.allow_other,
        )
        _config.save(cfg, cfg_path)
    registry_path = str(_registry(args).path)
    return _run_daemon(
        str(cfg.mountpoint),
        registry_path,
        cfg.cache_ttl_seconds,
        allow_root=cfg.allow_root,
        allow_other=cfg.allow_other,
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


def _cmd_edit(args) -> int:
    fields: dict = {}
    if args.template is not None:
        fields["template"] = args.template
    elif args.template_file is not None:
        fields["template"] = Path(args.template_file).read_text()
    if args.auth is not None:
        fields["auth"] = args.auth
    if args.token_path is not None:
        fields["token_path"] = args.token_path
    if args.mode is not None:
        fields["mode"] = args.mode

    if not fields:
        print(
            "opfs: edit requires at least one of --template, "
            "--template-file, --auth, --token-path, --mode",
            file=sys.stderr,
        )
        return 2

    try:
        _registry(args).update(args.name, **fields)
    except KeyError:
        print(
            f"opfs: no such entry: {args.name}",
            file=sys.stderr,
        )
        return 2
    except RegistryError as e:
        print(f"opfs: {e}", file=sys.stderr)
        return 2
    return 0


def _cmd_service(args) -> int:
    action = args.service_command
    if action == "install":
        return _cmd_service_install()
    if action == "uninstall":
        return _cmd_service_uninstall()
    if action in {"start", "stop", "enable", "disable", "status"}:
        return _systemctl(action, SERVICE_UNIT_NAME)
    print(
        f"opfs: unknown service action: {action}",
        file=sys.stderr,
    )
    return 2


def _cmd_service_install() -> int:
    unit_dir = _systemd_user_dir()
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_path = unit_dir / SERVICE_UNIT_NAME
    unit_path.write_text(_build_unit_body())
    rc = _systemctl("daemon-reload")
    if rc == 0:
        print(f"installed {unit_path}")
        print("next: opfs service enable && " "opfs service start")
    return rc


def _cmd_service_uninstall() -> int:
    _systemctl("stop", SERVICE_UNIT_NAME)
    _systemctl("disable", SERVICE_UNIT_NAME)
    unit_path = _systemd_user_dir() / SERVICE_UNIT_NAME
    if unit_path.exists():
        unit_path.unlink()
    return _systemctl("daemon-reload")


_HANDLERS = {
    "add": _cmd_add,
    "rm": _cmd_rm,
    "ls": _cmd_ls,
    "show": _cmd_show,
    "render": _cmd_render,
    "mount": _cmd_mount,
    "umount": _cmd_umount,
    "status": _cmd_status,
    "edit": _cmd_edit,
    "service": _cmd_service,
}


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    return _HANDLERS[args.command](args)
