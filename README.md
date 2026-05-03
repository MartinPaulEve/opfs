# opfs

`opfs` is a Linux FUSE filesystem that resolves files to 1Password
vault items on read. The plaintext contents of those files are never
written to disk — they are rendered on demand by invoking the
1Password `op` CLI when something opens the file.

The motivating use case is an `/etc/fstab` line that needs a
`credentials=/path/to/file` argument (e.g. for CIFS/SMB shares):
instead of a plaintext credentials file on disk, the file lives in
the `opfs` mount and its contents are produced fresh from a
1Password item every time the mount runs.

It is also useful for any other "this app insists on reading the
secret from a file" situation — `.env` files, single-line API key
files, etc.

## Status

Linux only. Read-only filesystem. CLI-managed.

## Requirements

- Linux with FUSE (`fusermount` / `fusermount3`).
- Python 3.12 or newer.
- [`uv`](https://docs.astral.sh/uv/) for development and running
  (this project uses `uv` exclusively — do not use `pip`).
- The 1Password CLI [`op`](https://developer.1password.com/docs/cli)
  on your `$PATH`. Either:
  - the desktop app installed and unlocked (recommended for
    interactive use), or
  - a service-account token in a file (recommended for headless
    or automated mounts).

## Installation

Clone this repository and install with `uv`:

```bash
git clone <this-repo> opfs
cd opfs
uv sync
```

The `uv sync` command creates a `.venv` and installs runtime and
development dependencies. After that, all commands are run via
`uv run`.

The project exposes two entry points:

- `opfs` — the management CLI.
- `opfs-daemon` — the foreground FUSE daemon (also reachable via
  `opfs mount`).

## Concepts

- **Entry.** A named virtual file. Each entry has a *template* (a
  string with zero or more 1Password references), an *auth mode*
  (`desktop` or `service-account`), an optional service-account
  token path, and a Unix file mode (default `0600`).
- **Template.** Plain text with `{{ op://Vault/Item/field }}`
  references. The template is fed to `op inject`, which substitutes
  each reference for the secret it points at. The whole `op inject`
  template syntax is available — see
  <https://developer.1password.com/docs/cli/secret-references>.
- **Mount point.** A directory the daemon mounts. Each entry
  appears as one regular file inside it. Default `~/.opfs`,
  configurable.
- **Registry.** `~/.config/opfs/registry.json`. Managed by the CLI;
  you do not need to edit it by hand.
- **Config.** `~/.config/opfs/config.toml`. Holds the mount point
  and the read cache TTL.

## Configuration

Both files live under `~/.config/opfs/` by default. You can
override either with the global `--registry PATH` and
`--config PATH` flags on every `opfs` subcommand.

`config.toml` example:

```toml
mountpoint = "/home/martin/.opfs"
cache_ttl_seconds = 15
allow_root = true
allow_other = false
```

`cache_ttl_seconds` controls how long a rendered template's bytes
are kept in the daemon's in-process cache. Setting it to `0`
disables caching (every read hits `op`). The default of 15 seconds
is intended to coalesce repeated reads from a single consumer
(e.g. `mount.cifs`) without keeping secrets in memory longer than
necessary.

`allow_root` (default `true`) lets root processes — most
importantly `mount.cifs` and other privileged tools — read files
inside the mount. Without this, an `/etc/fstab` entry that
references a credentials file inside the opfs mount fails with
`Permission denied`, because the FUSE access check rejects root
*before* the file mode is consulted.

`allow_other` (default `false`) lets *any* user on the host read
the mount. Most personal setups don't need this; leave it off
unless you specifically need cross-user access.

**Both flags require a one-time root edit to `/etc/fuse.conf`.**
Uncomment (or add) the line:

```
user_allow_other
```

Without that, the kernel refuses to honour `allow_root` /
`allow_other` for non-root mounts and the daemon will fail to
start. The setting is system-wide and only needs to be done once.

## Quick start: a CIFS credentials file

This is the original motivating example.

1. Make sure the 1Password desktop app is installed, that
   `op` is on your `$PATH`, and that you have signed in. Test:
   ```bash
   echo 'hello' | op inject     # should print "hello"
   ```

2. Add an entry called `nas-cifs` whose template builds a
   `mount.cifs` credentials file from three fields of an item
   stored in the `Personal` vault, called `NAS`:

   ```bash
   uv run opfs add nas-cifs --template 'username={{ op://Personal/NAS/username }}
   password={{ op://Personal/NAS/password }}
   domain={{ op://Personal/NAS/domain }}
   '
   ```

3. Verify it renders correctly:

   ```bash
   uv run opfs render nas-cifs
   ```

   You should see something like:

   ```
   username=martin
   password=hunter2
   domain=WORKGROUP
   ```

4. Mount the filesystem (foreground; either run it under a
   terminal you keep open, append `&` to background it, or wrap
   it in a systemd user unit — see below):

   ```bash
   uv run opfs mount
   ```

5. Add an `/etc/fstab` line referencing the file inside the
   mount:

   ```
   //nas/share /mnt/nas cifs credentials=/home/martin/.opfs/nas-cifs,uid=1000,gid=1000,iocharset=utf8 0 0
   ```

6. Mount when needed (after the desktop app is unlocked):

   ```bash
   sudo mount /mnt/nas
   ```

## Other examples

### Single-field file (e.g. an OpenAI API key)

```bash
uv run opfs add openai \
  --template '{{ op://Personal/OpenAI/credential }}'
```

The file `~/.opfs/openai` will then contain only the API key, with
no surrounding noise — handy for tools that expect the file's
contents to be the credential verbatim.

### .env file

```bash
cat > /tmp/myapp.env.tpl <<'EOF'
DATABASE_URL={{ op://Work/Postgres/connection-string }}
SECRET_KEY={{ op://Work/MyApp/secret-key }}
EOF
uv run opfs add myapp-env --template-file /tmp/myapp.env.tpl
rm /tmp/myapp.env.tpl
```

Now `~/.opfs/myapp-env` is a fully-rendered `.env` file backed
entirely by 1Password.

### Headless / service-account auth

When you need an entry that resolves without the desktop app
being unlocked (e.g. a non-interactive script), use a 1Password
service account.

1. Create a service-account token in the 1Password web UI and
   save it to a file with strict permissions:

   ```bash
   install -m 0600 /dev/null ~/.config/opfs/op-token
   $EDITOR ~/.config/opfs/op-token   # paste the token
   ```

2. Add an entry that uses it:

   ```bash
   uv run opfs add automation-key \
     --auth service-account \
     --token-path ~/.config/opfs/op-token \
     --template '{{ op://Automation/CIKey/credential }}'
   ```

   The daemon will read the token from that file at resolve time
   and pass it to `op` as `OP_SERVICE_ACCOUNT_TOKEN` — the token
   itself never appears on the command line.

## CLI reference

All commands accept the global flags `--registry PATH` and
`--config PATH`.

```
opfs add NAME  (--template STR | --template-file PATH)
               [--auth desktop|service-account]
               [--token-path PATH]
               [--mode 0600]
opfs edit NAME [--template STR | --template-file PATH]
               [--auth desktop|service-account]
               [--token-path PATH]
               [--mode 0644]
opfs rm NAME
opfs ls
opfs show NAME
opfs render NAME
opfs mount [--mountpoint PATH]
opfs umount
opfs status
opfs service install | uninstall
opfs service start | stop | enable | disable | status
```

Useful behaviour:

- `opfs render NAME` resolves the template and writes the result
  to stdout. Use it to verify a new entry without actually
  mounting.
- `opfs edit NAME` updates an existing entry in place. Pass any
  combination of `--template`, `--template-file`, `--auth`,
  `--token-path`, `--mode`. Fields you don't pass are left
  alone. Switching back to `--auth desktop` automatically drops
  the stored service-account token path.
- `opfs mount --mountpoint /tmp/foo` persists the new mount point
  to `~/.config/opfs/config.toml`. Subsequent `opfs umount` and
  `opfs status` calls use the same path.
- `opfs umount` runs `fusermount -u <mountpoint>`. If the mount
  is busy, unmount its consumers first.
- `opfs status` reads `/proc/mounts` to determine whether the
  configured mount point is currently mounted.

### Editing an entry

```bash
# change just the template
uv run opfs edit nas-cifs --template-file ./nas.tpl

# bump the mode to 0644 (rare — credentials should usually be 0600)
uv run opfs edit nas-cifs --mode 0644

# switch from desktop auth to a service-account token
uv run opfs edit automation-key \
  --auth service-account \
  --token-path ~/.config/opfs/op-token

# switch back to desktop auth (drops the stored token path)
uv run opfs edit automation-key --auth desktop
```

If you don't pass any flag, `opfs edit` exits with an error —
this is intentional, to avoid silent no-ops.

## Running as a user service

`opfs service` manages a systemd user unit that runs the FUSE
daemon in the background. No root required.

```bash
# write ~/.config/systemd/user/opfs.service and reload the
# user-instance daemon. The unit's ExecStart points at whichever
# `opfs-daemon` binary is currently on your $PATH (e.g. the one
# installed into your uv venv).
uv run opfs service install

# enable so it starts on next login, and start it now
uv run opfs service enable
uv run opfs service start

# inspect
uv run opfs service status

# stop / disable / completely remove
uv run opfs service stop
uv run opfs service disable
uv run opfs service uninstall   # also stops + disables, removes unit file
```

`opfs service start` / `stop` / `enable` / `disable` / `status`
are thin wrappers around `systemctl --user <action>
opfs.service`, so you can also use raw `systemctl --user` if you
prefer.

Notes:

- The service runs as your user. Files inside the mount are
  owned by you with mode `0600`.
- Desktop-auth entries only resolve while the 1Password
  desktop app is unlocked — i.e. while you are logged in to
  your graphical session. The unit will run regardless, but
  reads will return `EIO` until the app is unlocked.
- For headless operation use service-account entries
  (see the previous section).
- After running `opfs service install` from a uv-managed
  checkout, the unit's `ExecStart` will reference the
  `opfs-daemon` inside that project's `.venv`. If you move the
  project, re-run `opfs service install` to regenerate the unit
  file.

## Security notes

- Files are mode `0600` (owner read only) by default.
- The mount is single-user; `allow_other` is off.
- The daemon refuses to open files for writing — the filesystem
  is read-only.
- Plaintext credential bytes live only in memory inside the
  daemon, for at most `cache_ttl_seconds` seconds, and only while
  a file handle is open.
- Service-account token files should themselves be mode `0600`.

## Development

This project uses strict TDD with `uv`-managed tooling.

```bash
uv sync                       # install runtime + dev deps
uv run pytest                 # run the test suite
uv run ruff check             # lint
uv run black --check .        # check formatting
uv run black .                # apply formatting
```

All `op` subprocess calls are mocked in the test suite — no
1Password account is required to run the tests.

Project layout:

```
src/opfs/
  config.py       # ~/.config/opfs/config.toml
  registry.py     # ~/.config/opfs/registry.json
  resolver.py     # render(template, auth) -> bytes via op inject
  fuse.py         # OpFS Operations subclass
  daemon.py       # FUSE mount loop + opfs-daemon entry point
  cli.py          # opfs management CLI

tests/
  test_config.py
  test_registry.py
  test_resolver.py
  test_fuse.py
  test_cli.py

docs/superpowers/specs/2026-05-03-opfs-design.md
```

## Troubleshooting

**`op inject` failed: authorization prompt dismissed.** The
1Password desktop app is locked or the prompt was dismissed.
Unlock the app and try again. For service-account entries this
error means the token file is missing or invalid.

**`fusermount: failed to access mountpoint ...: Permission denied`.**
The mount point is owned by another user. Either point at a
directory you own (`opfs mount --mountpoint ~/.opfs`) or chown
the existing one.

**`fusermount: bad mount point ...: Transport endpoint is not
connected`.** The previous daemon died without unmounting. Run
`opfs umount` (or `fusermount -u <mountpoint>`) and start again.

**`getattr` returns size 0 for a file I have not opened yet.**
Expected: opfs cannot know a file's size without resolving it,
and resolving requires hitting `op`. Once the file is opened
(read), the size becomes correct. Programs that `stat()` and
then `read()` work fine.

**Reads return `EIO`.** Look at the daemon's stderr — the
underlying `op` failure (locked, network issue, missing item) is
printed there.

**`sudo mount /mnt/foo` says "Permission denied" reading a file
inside the opfs mount, and no 1Password prompt appears.** This
is the FUSE access check rejecting root before the daemon ever
sees the request — and yet the same file reads fine as your
user from the same terminal. Two things are needed:

1. `allow_root = true` in `~/.config/opfs/config.toml`
   (the default since this version).
2. `user_allow_other` uncommented in `/etc/fuse.conf`
   (one-time, system-wide, requires sudo).

Then unmount and remount opfs (`opfs umount && opfs service
restart`, or stop and start the foreground `opfs mount`) so the
new flag takes effect.

**The daemon refuses to start with "fuse: option allow_root
only allowed if 'user_allow_other' is set in /etc/fuse.conf".**
Exactly what it says — uncomment `user_allow_other` in
`/etc/fuse.conf` and try again.
