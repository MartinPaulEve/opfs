"""Tests for opfs.registry."""

from __future__ import annotations

import json

import pytest

from opfs.registry import Registry, RegistryError


def make_registry(tmp_path):
    return Registry(tmp_path / "registry.json")


def test_load_empty_when_file_missing(tmp_path):
    reg = make_registry(tmp_path)

    assert reg.load() == {}


def test_add_then_get_round_trip(tmp_path):
    reg = make_registry(tmp_path)

    reg.add(
        "nas",
        template="username={{ op://Personal/NAS/username }}\n",
        auth="desktop",
    )
    entry = reg.get("nas")

    assert entry["template"] == ("username={{ op://Personal/NAS/username }}\n")
    assert entry["auth"] == "desktop"
    assert entry["mode"] == "0600"


def test_add_persists_to_disk(tmp_path):
    reg = make_registry(tmp_path)

    reg.add("a", template="x", auth="desktop")

    on_disk = json.loads((tmp_path / "registry.json").read_text())
    assert "a" in on_disk["entries"]
    assert on_disk["entries"]["a"]["template"] == "x"


def test_add_rejects_duplicate(tmp_path):
    reg = make_registry(tmp_path)
    reg.add("a", template="x", auth="desktop")

    with pytest.raises(RegistryError):
        reg.add("a", template="y", auth="desktop")


def test_add_rejects_invalid_name(tmp_path):
    reg = make_registry(tmp_path)

    with pytest.raises(RegistryError):
        reg.add("with/slash", template="x", auth="desktop")


def test_add_rejects_unknown_auth(tmp_path):
    reg = make_registry(tmp_path)

    with pytest.raises(RegistryError):
        reg.add("a", template="x", auth="bogus")


def test_add_service_account_requires_token_path(tmp_path):
    reg = make_registry(tmp_path)

    with pytest.raises(RegistryError):
        reg.add("a", template="x", auth="service-account")


def test_add_service_account_requires_existing_token_file(tmp_path):
    reg = make_registry(tmp_path)
    missing = tmp_path / "missing-token"

    with pytest.raises(RegistryError):
        reg.add(
            "a",
            template="x",
            auth="service-account",
            token_path=str(missing),
        )


def test_add_service_account_accepts_existing_token(tmp_path):
    reg = make_registry(tmp_path)
    token = tmp_path / "tok"
    token.write_text("ops_xxx")

    reg.add(
        "a",
        template="x",
        auth="service-account",
        token_path=str(token),
    )

    entry = reg.get("a")
    assert entry["auth"] == "service-account"
    assert entry["service_account_token_path"] == str(token)


def test_remove_deletes_entry(tmp_path):
    reg = make_registry(tmp_path)
    reg.add("a", template="x", auth="desktop")
    reg.add("b", template="y", auth="desktop")

    reg.remove("a")

    assert reg.list() == ["b"]


def test_remove_missing_raises(tmp_path):
    reg = make_registry(tmp_path)

    with pytest.raises(KeyError):
        reg.remove("nope")


def test_get_missing_raises(tmp_path):
    reg = make_registry(tmp_path)

    with pytest.raises(KeyError):
        reg.get("nope")


def test_list_returns_sorted_names(tmp_path):
    reg = make_registry(tmp_path)
    reg.add("zeta", template="x", auth="desktop")
    reg.add("alpha", template="x", auth="desktop")
    reg.add("mu", template="x", auth="desktop")

    assert reg.list() == ["alpha", "mu", "zeta"]
