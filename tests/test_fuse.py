"""Tests for opfs.fuse (OpFS Operations subclass)."""

from __future__ import annotations

import errno
import os
import stat

import pytest
from fuse import FuseOSError

from opfs.fuse import OpFS
from opfs.resolver import ResolveError


class FakeRegistry:
    def __init__(self, entries):
        self._entries = entries

    def list(self):
        return sorted(self._entries.keys())

    def get(self, name):
        if name not in self._entries:
            raise KeyError(name)
        return self._entries[name]


def make_fs(entries=None, resolver=None):
    if entries is None:
        entries = {
            "alpha": {
                "template": "alpha-template",
                "auth": "desktop",
                "mode": "0600",
            },
        }
    if resolver is None:

        def resolver(template, auth):
            return b"RENDERED:" + template.encode()

    return OpFS(FakeRegistry(entries), resolver)


def test_getattr_root_is_directory():
    fs = make_fs()

    attrs = fs.getattr("/")

    assert stat.S_ISDIR(attrs["st_mode"])
    assert attrs["st_mode"] & 0o777 == 0o500


def test_getattr_unknown_file_raises_enoent():
    fs = make_fs()

    with pytest.raises(FuseOSError) as ei:
        fs.getattr("/nope")

    assert ei.value.errno == errno.ENOENT


def test_getattr_known_file_is_regular_with_mode():
    fs = make_fs()

    attrs = fs.getattr("/alpha")

    assert stat.S_ISREG(attrs["st_mode"])
    assert attrs["st_mode"] & 0o777 == 0o600


def test_readdir_lists_entries_and_dotdot():
    fs = make_fs(
        entries={
            "a": {
                "template": "x",
                "auth": "desktop",
                "mode": "0600",
            },
            "b": {
                "template": "y",
                "auth": "desktop",
                "mode": "0600",
            },
        }
    )

    listing = list(fs.readdir("/", 0))

    assert "." in listing
    assert ".." in listing
    assert "a" in listing
    assert "b" in listing


def test_open_readonly_returns_int_handle():
    fs = make_fs()

    fh = fs.open("/alpha", os.O_RDONLY)

    assert isinstance(fh, int)


def test_open_write_is_refused():
    fs = make_fs()

    with pytest.raises(FuseOSError) as ei:
        fs.open("/alpha", os.O_WRONLY)

    assert ei.value.errno in (errno.EACCES, errno.EROFS)


def test_open_resolver_failure_raises_eio():
    def bad_resolver(template, auth):
        raise ResolveError("locked")

    fs = make_fs(resolver=bad_resolver)

    with pytest.raises(FuseOSError) as ei:
        fs.open("/alpha", os.O_RDONLY)

    assert ei.value.errno == errno.EIO


def test_read_returns_resolved_bytes_at_offset():
    captured = {}

    def resolver(template, auth):
        captured["template"] = template
        captured["auth"] = auth
        return b"hello world"

    fs = make_fs(resolver=resolver)
    fh = fs.open("/alpha", os.O_RDONLY)

    assert fs.read("/alpha", 5, 0, fh) == b"hello"
    assert fs.read("/alpha", 100, 6, fh) == b"world"
    assert captured["template"] == "alpha-template"
    assert captured["auth"]["mode"] == "desktop"


def test_release_drops_handle_state():
    fs = make_fs()
    fh = fs.open("/alpha", os.O_RDONLY)

    fs.release("/alpha", fh)

    with pytest.raises(FuseOSError) as ei:
        fs.read("/alpha", 5, 0, fh)
    assert ei.value.errno == errno.EBADF


def test_getattr_after_open_reports_correct_size():
    def resolver(template, auth):
        return b"abcdefghij"

    fs = make_fs(resolver=resolver)

    fs.open("/alpha", os.O_RDONLY)
    attrs = fs.getattr("/alpha")

    assert attrs["st_size"] == 10


def test_open_increments_handles():
    fs = make_fs()

    fh1 = fs.open("/alpha", os.O_RDONLY)
    fh2 = fs.open("/alpha", os.O_RDONLY)

    assert fh1 != fh2
