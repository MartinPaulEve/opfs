"""Tests for opfs.resolver."""

from __future__ import annotations

import subprocess

import pytest

from opfs.resolver import (
    CachingResolver,
    ResolveError,
    render,
)


class FakeRunner:
    def __init__(self, *, returncode=0, stdout=b"", stderr=b""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.calls: list[dict] = []

    def __call__(self, cmd, *, input, env, capture_output, check):
        self.calls.append(
            {
                "cmd": cmd,
                "input": input,
                "env": dict(env) if env is not None else None,
            }
        )
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=self.returncode,
            stdout=self.stdout,
            stderr=self.stderr,
        )


def test_render_pipes_template_to_op_inject():
    runner = FakeRunner(stdout=b"resolved")

    out = render(
        "username={{ op://X/Y/z }}",
        {"mode": "desktop"},
        runner=runner,
    )

    assert out == b"resolved"
    assert runner.calls[0]["cmd"][:2] == ["op", "inject"]
    assert runner.calls[0]["input"] == b"username={{ op://X/Y/z }}"


def test_render_desktop_does_not_set_token_env(monkeypatch):
    monkeypatch.delenv("OP_SERVICE_ACCOUNT_TOKEN", raising=False)
    runner = FakeRunner(stdout=b"x")

    render("t", {"mode": "desktop"}, runner=runner)

    env = runner.calls[0]["env"]
    assert "OP_SERVICE_ACCOUNT_TOKEN" not in env


def test_render_service_account_loads_token(tmp_path):
    token = tmp_path / "tok"
    token.write_text("ops_secret\n")
    runner = FakeRunner(stdout=b"x")

    render(
        "t",
        {
            "mode": "service-account",
            "token_path": str(token),
        },
        runner=runner,
    )

    env = runner.calls[0]["env"]
    assert env["OP_SERVICE_ACCOUNT_TOKEN"] == "ops_secret"


def test_render_service_account_strips_session_vars(tmp_path):
    token = tmp_path / "tok"
    token.write_text("ops_secret")
    runner = FakeRunner(stdout=b"x")

    render(
        "t",
        {
            "mode": "service-account",
            "token_path": str(token),
        },
        runner=runner,
    )

    env = runner.calls[0]["env"]
    for k in env:
        assert not k.startswith("OP_SESSION_")


def test_render_raises_on_nonzero_exit():
    runner = FakeRunner(returncode=1, stderr=b"locked")

    with pytest.raises(ResolveError) as ei:
        render("t", {"mode": "desktop"}, runner=runner)

    assert "locked" in str(ei.value)


def test_render_service_account_missing_token_raises(tmp_path):
    runner = FakeRunner()

    with pytest.raises(ResolveError):
        render(
            "t",
            {
                "mode": "service-account",
                "token_path": str(tmp_path / "missing"),
            },
            runner=runner,
        )


def test_caching_resolver_caches_within_ttl():
    calls: list[str] = []

    def fake_render(template, auth, *, runner=None):
        calls.append(template)
        return b"value"

    clock_now = [100.0]

    def clock():
        return clock_now[0]

    cache = CachingResolver(
        ttl_seconds=10,
        clock=clock,
        render_fn=fake_render,
    )

    cache.resolve("t", {"mode": "desktop"})
    clock_now[0] = 105.0
    cache.resolve("t", {"mode": "desktop"})

    assert len(calls) == 1


def test_caching_resolver_re_renders_after_ttl():
    calls: list[str] = []

    def fake_render(template, auth, *, runner=None):
        calls.append(template)
        return b"value"

    clock_now = [100.0]

    def clock():
        return clock_now[0]

    cache = CachingResolver(
        ttl_seconds=10,
        clock=clock,
        render_fn=fake_render,
    )

    cache.resolve("t", {"mode": "desktop"})
    clock_now[0] = 200.0
    cache.resolve("t", {"mode": "desktop"})

    assert len(calls) == 2


def test_caching_resolver_zero_ttl_disables_cache():
    calls: list[str] = []

    def fake_render(template, auth, *, runner=None):
        calls.append(template)
        return b"v"

    cache = CachingResolver(
        ttl_seconds=0,
        clock=lambda: 0.0,
        render_fn=fake_render,
    )

    cache.resolve("t", {"mode": "desktop"})
    cache.resolve("t", {"mode": "desktop"})

    assert len(calls) == 2


def test_caching_resolver_keys_on_template_and_auth():
    calls: list[tuple[str, str]] = []

    def fake_render(template, auth, *, runner=None):
        calls.append((template, auth["mode"]))
        return b"v"

    cache = CachingResolver(
        ttl_seconds=60,
        clock=lambda: 0.0,
        render_fn=fake_render,
    )

    cache.resolve("a", {"mode": "desktop"})
    cache.resolve("b", {"mode": "desktop"})
    cache.resolve(
        "a",
        {"mode": "service-account", "token_path": "/x"},
    )

    assert len(calls) == 3
