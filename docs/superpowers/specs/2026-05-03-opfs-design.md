# opfs — design

## Purpose

`opfs` is a Linux-only, user-space filesystem that exposes virtual
files whose contents are resolved on demand from 1Password vault items.
It exists so that on-disk credential files (e.g. CIFS credentials
referenced by `/etc/fstab`) can be backed by 1Password rather than
stored in plaintext on the host.

The system is Python, mounted via FUSE, and managed through a CLI.

## Goals

- A virtual file inside the mount, when read, returns bytes rendered
  from a user-defined template that may contain one or more 1Password
  references (`op://Vault/Item/field`).
- The 1Password reference is resolved at read time by invoking the
  `op` CLI in a subprocess. The plaintext credential is never written
  to disk.
- A CLI tool manages a registry of virtual files: add, remove, list,
  inspect, dry-run render.
- The mount point is user-configurable and stored in a config file.
- Per-entry authentication: either the user's already-unlocked
  1Password desktop app session or a service-account token file.

## Non-goals

- Auto-mounting at boot. The user mounts manually after the desktop
  app is unlocked (or, when using a service-account entry, whenever
  they choose).
- Writing to virtual files. The filesystem is read-only.
- Cross-platform support. Linux-only.
- Multi-user on the same mount. The mount is a per-user concern; the
  daemon runs as the user and files are mode `0600` owned by them.

## Architecture overview

```
+------------------+         +-----------------+
|  opfs CLI      |  RW     |  registry.json  |
|  (add/rm/ls/...) +-------->+                 |
+--------+---------+         +--------+--------+
         |                            ^
         | start/stop                 | RO
         v                            |
+------------------+         +--------+--------+
|  opfs daemon   |  read   |  config.toml    |
|  (FUSE)          +-------->+                 |
+--------+---------+         +-----------------+
         |
         | on read()
         v
+------------------+         +-----------------+
|   resolver       |  exec   |   op CLI        |
|   (op inject)    +-------->+                 |
+------------------+         +-----------------+
```

The daemon mounts `~/.opfs` (configurable). Each registry entry
appears as one regular file inside the mount. Reading a file triggers
the resolver, which renders the entry's template via `op inject`.

## Components

### `opfs.config`

Reads and writes `~/.config/opfs/config.toml`.

Fields:

- `mountpoint` (str, default `~/.opfs`) — absolute path the daemon
  mounts at.
- `cache_ttl_seconds` (int, default `15`) — short in-process cache
  to coalesce repeated reads of the same op reference. Set to `0` to
  disable.

The CLI's `mount` subcommand may write a new mountpoint into the
config when `--mountpoint` is given.

### `opfs.registry`

Reads and writes `~/.config/opfs/registry.json`.

Schema (JSON):

```json
{
  "entries": {
    "nas-cifs": {
      "template": "username={{ op://Personal/NAS/username }}\npassword={{ op://Personal/NAS/password }}\ndomain={{ op://Personal/NAS/domain }}\n",
      "auth": "desktop",
      "mode": "0600"
    },
    "openai-key": {
      "template": "{{ op://Personal/OpenAI/credential }}",
      "auth": "service-account",
      "service_account_token_path": "/home/martin/.config/opfs/op-token",
      "mode": "0600"
    }
  }
}
```

API (functions on a `Registry` object that wraps a path):

- `load() -> dict` — return entries dict; empty if file missing.
- `save(entries: dict) -> None` — atomic write (`os.replace`).
- `add(name, template, auth, token_path=None, mode='0600') -> None`
  — refuses if name already exists.
- `remove(name) -> None` — KeyError if missing.
- `get(name) -> dict` — KeyError if missing.
- `list() -> list[str]` — sorted entry names.

Validation: `name` must match `[A-Za-z0-9._-]+` (no slashes; FUSE
namespace is flat). `auth` must be `desktop` or `service-account`. If
`service-account`, `token_path` is required and must exist.

### `opfs.resolver`

Pure-Python helper that turns a template plus auth config into bytes.

Public function:

```python
def render(template: str, auth: dict, *, runner=subprocess_run) -> bytes
```

`auth` is a dict like `{"mode": "desktop"}` or
`{"mode": "service-account", "token_path": "/path"}`.

Behaviour:

1. Build an env dict. For `service-account`, read the token file
   and set `OP_SERVICE_ACCOUNT_TOKEN` (and unset any conflicting
   `OP_SESSION_*`). For `desktop`, leave the parent env intact.
2. Run `op inject -i -` with the template on stdin, capture stdout.
3. On non-zero exit, raise `ResolveError` with stderr.
4. Return `stdout` bytes.

A small TTL cache wraps `render()` keyed by
`(template, auth-fingerprint)`. The cache is opt-in from the daemon;
the resolver function itself is pure for testability.

`runner` is injected (defaults to `subprocess.run`) so tests can mock
it without monkey-patching `subprocess`.

### `opfs.fuse`

Implements a `fusepy` `Operations` subclass, `OpFS`. Constructor
takes a `Registry` and a `Resolver` (callable returning bytes given
an entry name). The class itself does no I/O at construction time
beyond reading the registry once on demand.

Implemented FUSE methods (read-only filesystem):

- `getattr(path, fh=None)` — root: directory mode `0500`. File:
  regular, mode from entry (`0600`), `st_size` is the size of the
  most-recent rendered bytes for that entry, or `0` if never read
  (some readers tolerate 0; daemon will resolve once on `open` and
  cache size for the file handle).
- `readdir(path, fh)` — yields `.`, `..`, and the registry's entry
  names (re-read from disk each call so newly added entries appear
  without a remount).
- `open(path, flags)` — refuse anything but `O_RDONLY`. Resolve the
  entry's template and stash the bytes against a fresh fh int.
- `read(path, size, offset, fh)` — slice the cached bytes for `fh`.
- `release(path, fh)` — drop cached bytes for `fh`.
- `access(path, amode)` — allow only owner read; deny otherwise.

Errors from the resolver surface as `FuseOSError(EIO)` and are logged
to stderr.

### `opfs.daemon`

Entry point `opfs-daemon` (also reachable via `opfs mount`) that:

1. Loads config and registry.
2. Creates the mountpoint directory if missing.
3. Constructs `OpFS` and hands it to `fusepy.FUSE(...)` with
   `foreground=True`, `nothreads=True`, `default_permissions=True`,
   `allow_other=False`.
4. Runs in the foreground until killed. Logs to stderr.

Backgrounding is the user's job (`&`, `nohup`, systemd user unit —
the README documents an example unit).

### `opfs.cli`

`argparse`-based entry point `opfs`. Subcommands:

| Command          | Effect                                                      |
| ---------------- | ----------------------------------------------------------- |
| `add NAME ...`   | Add a new entry. Template via `--template` or `--template-file`. Auth via `--auth desktop|service-account` (default `desktop`). `--token-path PATH` for service-account. |
| `rm NAME`        | Remove an entry.                                            |
| `ls`             | Print entry names, one per line.                            |
| `show NAME`      | Print template and auth config (not the resolved value).    |
| `render NAME`    | Resolve and print the rendered bytes to stdout. Useful for verifying a template before relying on it. |
| `mount [--mountpoint PATH]` | Run the daemon in the foreground. If `--mountpoint` is given, persist it to config first. |
| `umount`         | `fusermount -u <mountpoint>`.                               |
| `status`         | Print mountpoint and whether it is currently mounted.       |

All commands accept `--registry PATH` and `--config PATH` for tests
and unusual setups.

## Data flow on read

1. Userland program (e.g. `mount.cifs`) opens a file inside the
   mount, e.g. `/home/martin/.opfs/nas-cifs`.
2. Kernel forwards the `open` to the FUSE daemon.
3. Daemon looks up `nas-cifs` in the registry, reads its template
   and auth config.
4. Resolver checks its TTL cache; on miss, runs
   `op inject -i -` with the appropriate env, captures stdout.
5. Bytes are stashed against the file handle.
6. Subsequent `read` calls slice from those cached bytes until
   `release`.

The daemon never persists rendered bytes to disk and never logs them.

## Errors

| Failure                              | Behaviour                                |
| ------------------------------------ | ---------------------------------------- |
| Registry file missing                | Treat as empty registry; daemon mounts an empty directory. CLI commands that read entries raise. |
| Entry name not in registry           | `getattr`/`open` return `ENOENT`.        |
| `op inject` exit code non-zero       | `open` raises `FuseOSError(EIO)`. CLI `render` prints stderr and exits non-zero. |
| `op` binary not on PATH              | Same as above; stderr makes the cause obvious. |
| Service-account token path missing   | `ResolveError` before invoking `op`.     |
| Mountpoint already mounted           | `fusepy` raises; daemon prints a clear message and exits non-zero. |

## Security

- Files are mode `0600`, owner = user running the daemon.
- The daemon never writes plaintext to disk.
- Service-account token files are read directly into the subprocess
  env and never logged.
- The daemon refuses non-`O_RDONLY` opens.
- `allow_other` is off; only the mounting user can traverse the
  filesystem.

## Testing strategy

Strict red/green TDD per the project rules. Per-module test files:

- `tests/test_config.py` — round-trip `config.toml`, defaults,
  overrides; uses `tmp_path`.
- `tests/test_registry.py` — round-trip `registry.json`, validation,
  add/remove/list/get; uses `tmp_path`.
- `tests/test_resolver.py` — inject a fake `runner` callable. Verify
  it is called with `op inject -i -`, the template is on stdin, the
  env is correct for each auth mode, and stdout is returned. Verify
  `ResolveError` on non-zero exit.
- `tests/test_fuse.py` — instantiate `OpFS` with an in-memory
  registry and a fake resolver. Call `getattr`, `readdir`, `open`,
  `read`, `release` directly and assert their return values. No
  real mount.
- `tests/test_cli.py` — invoke the argparse entrypoint with a temp
  registry and config; assert behaviour on stdout/exit code; mock
  the daemon + resolver subprocess.

All `op` subprocess calls are mocked. No test mounts a real FUSE.

## Tooling

- `uv` for everything: `uv venv`, `uv sync`, `uv run pytest`,
  `uv run ruff check`, `uv run black --check .`.
- `pyproject.toml` declares deps (`fusepy`) and dev-deps (`pytest`,
  `ruff`, `black`).
- Line length 79 for both ruff and black.
- Python 3.12+.

## Layout

```
credential/
  pyproject.toml
  README.md
  __version__.py
  src/opfs/
    __init__.py
    config.py
    registry.py
    resolver.py
    fuse.py
    daemon.py
    cli.py
  tests/
    test_config.py
    test_registry.py
    test_resolver.py
    test_fuse.py
    test_cli.py
  docs/superpowers/specs/2026-05-03-opfs-design.md
```

## Open questions

None at design time. If `op inject` turns out to be unavailable in
some environments we will fall back to manually parsing
`{{ op://... }}` placeholders and calling `op read` per token, but
that is a resolver-internal change and does not affect the design.
