"""Tests for opfs.cli."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opfs import cli


@pytest.fixture
def env(tmp_path, monkeypatch):
    reg = tmp_path / "registry.json"
    cfg = tmp_path / "config.toml"
    return {
        "registry": str(reg),
        "config": str(cfg),
        "tmp_path": tmp_path,
    }


def run(env, *args):
    return cli.main(
        [
            "--registry",
            env["registry"],
            "--config",
            env["config"],
            *args,
        ]
    )


def test_add_with_template_inline(env, capsys):
    rc = run(env, "add", "k", "--template", "secret={{ op://A/B/c }}")

    assert rc == 0
    on_disk = json.loads(Path(env["registry"]).read_text())
    assert "k" in on_disk["entries"]
    assert on_disk["entries"]["k"]["template"] == ("secret={{ op://A/B/c }}")


def test_add_with_template_file(env, tmp_path):
    tmpl = tmp_path / "tmpl"
    tmpl.write_text("hello={{ op://X/Y/z }}\n")

    rc = run(env, "add", "k", "--template-file", str(tmpl))

    assert rc == 0
    on_disk = json.loads(Path(env["registry"]).read_text())
    assert on_disk["entries"]["k"]["template"] == ("hello={{ op://X/Y/z }}\n")


def test_add_service_account(env, tmp_path):
    token = tmp_path / "tok"
    token.write_text("ops_xxx")

    rc = run(
        env,
        "add",
        "k",
        "--template",
        "x",
        "--auth",
        "service-account",
        "--token-path",
        str(token),
    )

    assert rc == 0
    entry = json.loads(Path(env["registry"]).read_text())["entries"]["k"]
    assert entry["auth"] == "service-account"
    assert entry["service_account_token_path"] == str(token)


def test_add_duplicate_returns_nonzero(env, capsys):
    run(env, "add", "k", "--template", "x")
    rc = run(env, "add", "k", "--template", "y")

    assert rc != 0


def test_rm_removes_entry(env):
    run(env, "add", "k", "--template", "x")

    rc = run(env, "rm", "k")

    assert rc == 0
    assert json.loads(Path(env["registry"]).read_text())["entries"] == {}


def test_rm_missing_returns_nonzero(env):
    rc = run(env, "rm", "nope")
    assert rc != 0


def test_ls_lists_entries(env, capsys):
    run(env, "add", "b", "--template", "x")
    run(env, "add", "a", "--template", "x")
    capsys.readouterr()

    rc = run(env, "ls")

    out = capsys.readouterr().out
    assert rc == 0
    assert out.splitlines() == ["a", "b"]


def test_show_prints_template(env, capsys):
    run(env, "add", "k", "--template", "S={{ op://X/Y/z }}")
    capsys.readouterr()

    rc = run(env, "show", "k")

    out = capsys.readouterr().out
    assert rc == 0
    assert "S={{ op://X/Y/z }}" in out
    assert "desktop" in out


def test_render_calls_resolver(env, capsys, monkeypatch):
    run(env, "add", "k", "--template", "T")
    capsys.readouterr()

    captured = {}

    def fake_render(template, auth):
        captured["template"] = template
        captured["auth"] = auth
        return b"rendered-bytes"

    monkeypatch.setattr(cli, "_render", fake_render)

    rc = run(env, "render", "k")

    out = capsys.readouterr().out
    assert rc == 0
    assert "rendered-bytes" in out
    assert captured["template"] == "T"
    assert captured["auth"]["mode"] == "desktop"


def test_render_resolver_failure_returns_nonzero(env, monkeypatch):
    from opfs.resolver import ResolveError

    run(env, "add", "k", "--template", "T")

    def bad_render(template, auth):
        raise ResolveError("locked")

    monkeypatch.setattr(cli, "_render", bad_render)

    rc = run(env, "render", "k")
    assert rc != 0


def test_mount_invokes_daemon_with_configured_mountpoint(env, monkeypatch):
    captured = {}

    def fake_mount(mountpoint, registry_path, cache_ttl):
        captured["mountpoint"] = mountpoint
        captured["registry"] = registry_path
        captured["ttl"] = cache_ttl
        return 0

    monkeypatch.setattr(cli, "_run_daemon", fake_mount)

    rc = run(
        env,
        "mount",
        "--mountpoint",
        str(env["tmp_path"] / "mnt"),
    )

    assert rc == 0
    assert captured["mountpoint"] == str(env["tmp_path"] / "mnt")
    assert captured["registry"] == env["registry"]


def test_mount_persists_mountpoint_to_config(env, monkeypatch):
    monkeypatch.setattr(cli, "_run_daemon", lambda *a, **k: 0)

    run(
        env,
        "mount",
        "--mountpoint",
        str(env["tmp_path"] / "mnt"),
    )

    from opfs import config as cfg

    loaded = cfg.load(Path(env["config"]))
    assert loaded.mountpoint == env["tmp_path"] / "mnt"


def test_umount_calls_fusermount(env, monkeypatch):
    from opfs import config as cfg

    cfg.save(
        cfg.Config(
            mountpoint=env["tmp_path"] / "mnt",
            cache_ttl_seconds=15,
        ),
        Path(env["config"]),
    )

    captured = {}

    def fake_umount(mountpoint):
        captured["mountpoint"] = mountpoint
        return 0

    monkeypatch.setattr(cli, "_fusermount_unmount", fake_umount)

    rc = run(env, "umount")

    assert rc == 0
    assert captured["mountpoint"] == str(env["tmp_path"] / "mnt")


def test_status_reports_unmounted(env, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_is_mounted", lambda _: False)

    rc = run(env, "status")

    out = capsys.readouterr().out
    assert rc == 0
    assert "not mounted" in out.lower()


def test_status_reports_mounted(env, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_is_mounted", lambda _: True)

    rc = run(env, "status")

    out = capsys.readouterr().out
    assert rc == 0
    assert "mounted" in out.lower()
    assert "not mounted" not in out.lower()
