"""Read/write the opfs entry registry (registry.json)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

DEFAULT_REGISTRY_PATH = Path.home() / ".config" / "opfs" / "registry.json"

_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_VALID_AUTH = {"desktop", "service-account"}


class RegistryError(Exception):
    pass


class Registry:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_REGISTRY_PATH

    def load(self) -> dict:
        if not self.path.exists():
            return {}
        with self.path.open() as fh:
            data = json.load(fh)
        return dict(data.get("entries", {}))

    def save(self, entries: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps({"entries": entries}, indent=2, sort_keys=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(body)
        os.replace(tmp, self.path)

    def add(
        self,
        name: str,
        template: str,
        auth: str = "desktop",
        token_path: str | None = None,
        mode: str = "0600",
    ) -> None:
        if not _NAME_RE.match(name):
            raise RegistryError(f"invalid entry name: {name!r}")
        if auth not in _VALID_AUTH:
            raise RegistryError(f"unknown auth mode: {auth!r}")
        if auth == "service-account":
            if not token_path:
                raise RegistryError(
                    "service-account auth requires --token-path"
                )
            if not Path(token_path).exists():
                raise RegistryError(f"token path does not exist: {token_path}")

        entries = self.load()
        if name in entries:
            raise RegistryError(f"entry already exists: {name}")

        entry: dict = {
            "template": template,
            "auth": auth,
            "mode": mode,
        }
        if auth == "service-account":
            entry["service_account_token_path"] = token_path
        entries[name] = entry
        self.save(entries)

    def remove(self, name: str) -> None:
        entries = self.load()
        if name not in entries:
            raise KeyError(name)
        del entries[name]
        self.save(entries)

    def get(self, name: str) -> dict:
        entries = self.load()
        if name not in entries:
            raise KeyError(name)
        return entries[name]

    def list(self) -> list[str]:
        return sorted(self.load().keys())

    def update(
        self,
        name: str,
        *,
        template: str | None = None,
        auth: str | None = None,
        token_path: str | None = None,
        mode: str | None = None,
    ) -> None:
        entries = self.load()
        if name not in entries:
            raise KeyError(name)
        entry = dict(entries[name])

        if template is not None:
            entry["template"] = template
        if mode is not None:
            entry["mode"] = mode

        new_auth = auth if auth is not None else entry["auth"]
        if new_auth not in _VALID_AUTH:
            raise RegistryError(f"unknown auth mode: {new_auth!r}")

        if new_auth == "service-account":
            new_token = (
                token_path
                if token_path is not None
                else entry.get("service_account_token_path")
            )
            if not new_token:
                raise RegistryError(
                    "service-account auth requires --token-path"
                )
            if not Path(new_token).exists():
                raise RegistryError(f"token path does not exist: {new_token}")
            entry["auth"] = "service-account"
            entry["service_account_token_path"] = new_token
        else:
            entry["auth"] = "desktop"
            entry.pop("service_account_token_path", None)

        entries[name] = entry
        self.save(entries)
