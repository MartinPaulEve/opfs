"""Render templates into bytes by invoking the 1Password `op` CLI."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any


class ResolveError(Exception):
    pass


def _build_env(auth: dict[str, Any]) -> dict[str, str]:
    env = dict(os.environ)
    mode = auth.get("mode", "desktop")
    if mode == "desktop":
        return env
    if mode == "service-account":
        token_path = auth.get("token_path")
        if not token_path or not Path(token_path).exists():
            raise ResolveError(
                f"service-account token missing: {token_path!r}"
            )
        token = Path(token_path).read_text().strip()
        for k in list(env.keys()):
            if k.startswith("OP_SESSION_"):
                del env[k]
        env["OP_SERVICE_ACCOUNT_TOKEN"] = token
        return env
    raise ResolveError(f"unknown auth mode: {mode!r}")


def render(
    template: str,
    auth: dict[str, Any],
    *,
    runner: Callable[..., Any] = subprocess.run,
) -> bytes:
    env = _build_env(auth)
    result = runner(
        ["op", "inject"],
        input=template.encode() if isinstance(template, str) else template,
        env=env,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        stderr = (
            result.stderr.decode(errors="replace")
            if isinstance(result.stderr, bytes)
            else (result.stderr or "")
        )
        raise ResolveError(f"op inject failed: {stderr.strip()}")
    return result.stdout


def _auth_fingerprint(auth: dict[str, Any]) -> tuple:
    return tuple(sorted(auth.items()))


class CachingResolver:
    def __init__(
        self,
        ttl_seconds: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        render_fn: Callable[..., bytes] = render,
    ) -> None:
        self.ttl = int(ttl_seconds)
        self.clock = clock
        self.render_fn = render_fn
        self._cache: dict[tuple, tuple[float, bytes]] = {}

    def resolve(self, template: str, auth: dict[str, Any]) -> bytes:
        if self.ttl <= 0:
            return self.render_fn(template, auth)
        key = (template, _auth_fingerprint(auth))
        now = self.clock()
        cached = self._cache.get(key)
        if cached is not None:
            ts, value = cached
            if now - ts < self.ttl:
                return value
        value = self.render_fn(template, auth)
        self._cache[key] = (now, value)
        return value
