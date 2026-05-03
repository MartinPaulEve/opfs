"""Tests for opfs.daemon.run_mount.

We don't actually mount FUSE in tests; we mock the FUSE class and
verify the right kwargs are forwarded.
"""

from __future__ import annotations

from opfs import daemon


class FakeFuse:
    instances: list = []

    def __init__(self, *args, **kwargs):
        FakeFuse.instances.append({"args": args, "kwargs": kwargs})


def test_run_mount_passes_allow_root_to_fuse(tmp_path, monkeypatch):
    FakeFuse.instances = []
    monkeypatch.setattr(daemon, "FUSE", FakeFuse)
    mountpoint = tmp_path / "mnt"

    daemon.run_mount(
        str(mountpoint),
        str(tmp_path / "registry.json"),
        cache_ttl=15,
        allow_root=True,
        allow_other=False,
    )

    assert FakeFuse.instances[0]["kwargs"]["allow_other"] is False
    assert FakeFuse.instances[0]["kwargs"]["allow_root"] is True


def test_run_mount_passes_allow_other(tmp_path, monkeypatch):
    FakeFuse.instances = []
    monkeypatch.setattr(daemon, "FUSE", FakeFuse)
    mountpoint = tmp_path / "mnt"

    daemon.run_mount(
        str(mountpoint),
        str(tmp_path / "registry.json"),
        cache_ttl=0,
        allow_root=False,
        allow_other=True,
    )

    assert FakeFuse.instances[0]["kwargs"]["allow_other"] is True
    assert FakeFuse.instances[0]["kwargs"]["allow_root"] is False


def test_run_mount_creates_mountpoint_directory(tmp_path, monkeypatch):
    FakeFuse.instances = []
    monkeypatch.setattr(daemon, "FUSE", FakeFuse)
    mountpoint = tmp_path / "newdir" / "mnt"

    daemon.run_mount(
        str(mountpoint),
        str(tmp_path / "registry.json"),
        cache_ttl=0,
        allow_root=True,
        allow_other=False,
    )

    assert mountpoint.exists()
    assert mountpoint.is_dir()


def test_run_mount_defaults_match_config(tmp_path, monkeypatch):
    FakeFuse.instances = []
    monkeypatch.setattr(daemon, "FUSE", FakeFuse)
    mountpoint = tmp_path / "mnt"

    daemon.run_mount(
        str(mountpoint),
        str(tmp_path / "registry.json"),
        cache_ttl=15,
    )

    kwargs = FakeFuse.instances[0]["kwargs"]
    assert kwargs["allow_root"] is True
    assert kwargs["allow_other"] is False
    assert kwargs["foreground"] is True
    assert kwargs["ro"] is True
