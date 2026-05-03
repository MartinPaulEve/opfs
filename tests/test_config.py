"""Tests for opfs.config."""

from __future__ import annotations

from pathlib import Path

from opfs import config as cfg


def test_load_returns_defaults_when_file_missing(tmp_path):
    path = tmp_path / "nope.toml"

    result = cfg.load(path)

    assert result.mountpoint == cfg.DEFAULT_MOUNTPOINT
    assert result.cache_ttl_seconds == cfg.DEFAULT_CACHE_TTL_SECONDS


def test_save_then_load_round_trip(tmp_path):
    path = tmp_path / "config.toml"
    original = cfg.Config(
        mountpoint=tmp_path / "mnt",
        cache_ttl_seconds=42,
    )

    cfg.save(original, path)
    reloaded = cfg.load(path)

    assert reloaded.mountpoint == tmp_path / "mnt"
    assert reloaded.cache_ttl_seconds == 42


def test_load_expands_tilde_in_mountpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / "config.toml"
    path.write_text('mountpoint = "~/somewhere"\ncache_ttl_seconds = 7\n')

    result = cfg.load(path)

    assert result.mountpoint == tmp_path / "somewhere"
    assert result.cache_ttl_seconds == 7


def test_save_creates_parent_directory(tmp_path):
    path = tmp_path / "nested" / "deeper" / "config.toml"
    config = cfg.Config(
        mountpoint=Path("/tmp/x"),
        cache_ttl_seconds=1,
    )

    cfg.save(config, path)

    assert path.exists()


def test_load_partial_file_uses_defaults_for_missing(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("cache_ttl_seconds = 99\n")

    result = cfg.load(path)

    assert result.mountpoint == cfg.DEFAULT_MOUNTPOINT
    assert result.cache_ttl_seconds == 99


def test_load_defaults_have_allow_root_true(tmp_path):
    result = cfg.load(tmp_path / "missing.toml")

    assert result.allow_root is True
    assert result.allow_other is False


def test_load_reads_allow_root_and_allow_other(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("allow_root = false\nallow_other = true\n")

    result = cfg.load(path)

    assert result.allow_root is False
    assert result.allow_other is True


def test_save_round_trips_access_flags(tmp_path):
    path = tmp_path / "config.toml"
    cfg.save(
        cfg.Config(
            mountpoint=tmp_path / "mnt",
            cache_ttl_seconds=1,
            allow_root=False,
            allow_other=True,
        ),
        path,
    )

    reloaded = cfg.load(path)

    assert reloaded.allow_root is False
    assert reloaded.allow_other is True
