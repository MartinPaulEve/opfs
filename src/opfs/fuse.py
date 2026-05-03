"""FUSE Operations subclass that exposes registry entries as files."""

from __future__ import annotations

import errno
import os
import stat
import time
from collections.abc import Callable

from fuse import FuseOSError, Operations

from opfs.resolver import ResolveError


def _parse_mode(s: str) -> int:
    return int(s, 8)


class OpFS(Operations):
    def __init__(
        self,
        registry,
        resolver: Callable[[str, dict], bytes],
    ) -> None:
        self.registry = registry
        self.resolver = resolver
        self._uid = os.getuid()
        self._gid = os.getgid()
        self._next_fh = 1
        self._handles: dict[int, bytes] = {}
        self._sizes: dict[str, int] = {}

    def _strip_leading_slash(self, path: str) -> str:
        return path.lstrip("/")

    def _entry_or_enoent(self, name: str) -> dict:
        try:
            return self.registry.get(name)
        except KeyError:
            raise FuseOSError(errno.ENOENT) from None

    def access(self, path, amode):
        if amode & os.W_OK:
            raise FuseOSError(errno.EACCES)
        return 0

    def getattr(self, path, fh=None):
        now = time.time()
        common = {
            "st_uid": self._uid,
            "st_gid": self._gid,
            "st_atime": now,
            "st_mtime": now,
            "st_ctime": now,
            "st_nlink": 1,
        }
        if path == "/":
            return {
                **common,
                "st_mode": stat.S_IFDIR | 0o500,
                "st_nlink": 2,
                "st_size": 0,
            }
        name = self._strip_leading_slash(path)
        entry = self._entry_or_enoent(name)
        mode = _parse_mode(entry.get("mode", "0600"))
        size = self._sizes.get(name, 0)
        return {
            **common,
            "st_mode": stat.S_IFREG | mode,
            "st_size": size,
        }

    def readdir(self, path, fh):
        yield "."
        yield ".."
        yield from self.registry.list()

    def open(self, path, flags):
        if flags & (os.O_WRONLY | os.O_RDWR):
            raise FuseOSError(errno.EACCES)
        name = self._strip_leading_slash(path)
        entry = self._entry_or_enoent(name)
        auth: dict = {"mode": entry.get("auth", "desktop")}
        if entry.get("service_account_token_path"):
            auth["token_path"] = entry["service_account_token_path"]
        try:
            data = self.resolver(entry["template"], auth)
        except ResolveError:
            raise FuseOSError(errno.EIO) from None
        fh = self._next_fh
        self._next_fh += 1
        self._handles[fh] = data
        self._sizes[name] = len(data)
        return fh

    def read(self, path, size, offset, fh):
        if fh not in self._handles:
            raise FuseOSError(errno.EBADF)
        data = self._handles[fh]
        return data[offset : offset + size]

    def release(self, path, fh):
        self._handles.pop(fh, None)
        return 0
