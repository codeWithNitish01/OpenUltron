# Ultron on native Windows

Phase-1 of the native-Windows-support RFC (#298). Mirrors the Linux
(`deploy/systemd/`) and macOS (`deploy/launchd/`) deployments — but for
PowerShell, without WSL2 or Docker.

## One-liner install

In an elevated-or-regular PowerShell:

```powershell
irm https://codeWithNitish01.github.io/OpenUltron/install.ps1 | iex
```

What it does:

1. Refuses non-Windows hosts and Windows < 10 1809.
2. Checks Python 3.11 – 3.13 (3.14 has no numpy wheels yet — see #432).
3. Checks `git` on PATH.
4. Installs `uv` (https://astral.sh/uv) if absent.
5. Clones the Ultron repository to `%LOCALAPPDATA%\Ultron`
   (override with `$env:OPENJARVIS_HOME`).
6. Runs `uv sync --extra desktop --group desktop-native` so the FastAPI server,
   speech backend, and native extension are importable.
7. Optionally prompts to register a scheduled task that auto-starts the
   server at logon.

Flags (when invoked directly rather than via `irm | iex`):

| Flag | Effect |
|------|--------|
| `-Service` | Register the scheduled task without prompting |
| `-SkipService` | Don't prompt; don't register |
| `-Force` | Re-run all steps even if already done |
| `-NoGui` | Don't open the settings window at the end |

`irm | iex` can't pass `param()` args into a piped script string, so
the same knobs are honored via env vars when the corresponding flag is
absent:

```powershell
$env:OPENJARVIS_SKIP_SERVICE = '1'
irm https://codeWithNitish01.github.io/OpenUltron/install.ps1 | iex
```

The available env vars: `OPENJARVIS_SKIP_SERVICE`, `OPENJARVIS_SERVICE`,
`OPENJARVIS_FORCE`, `OPENJARVIS_NO_GUI`. If you need richer control, save the
script first (`irm ... -OutFile install.ps1; .\install.ps1 -Force`).

## Settings window

The last thing the installer does is open a settings window — which AI Ultron
thinks with, its key, the model, the name it calls you, and the city it uses for
weather and time. Answering it is optional: every field keeps its current value
and the window saves only what you change.

Reopen it at any time by double-clicking `Ultron Settings.cmd` in
`%LOCALAPPDATA%\Ultron\bin`, or:

```powershell
$src = "$env:LOCALAPPDATA\Ultron\src"
powershell -NoProfile -ExecutionPolicy Bypass -STA -File "$src\deploy\windows\setup-gui.ps1" -SrcDir $src
```

`-STA` is required: the window is WPF, which needs single-threaded apartment
mode. Windows PowerShell 5.1 `powershell.exe` is STA by default; `pwsh` 6 and
later are MTA, so the script exits with code 2 rather than failing obscurely.

The window reads and writes the same `cloud-keys.env` as `ultron --setup`, via
`python -m ultron.setup_ui`, so a provider or a rule added there shows up in the
window without the window changing. Your key is only ever sent to the module in
a temporary file — never as a command-line argument — and an empty key field
means "keep the one already stored".

The same model can be switched from a terminal without opening the window:

```powershell
ultron model use nvidia/nemotron-3.5-lightning-30b-a3b
```

## Manual scheduled-task setup

If you skipped the prompt during install, you can register / inspect /
remove the task with `ultron-service.ps1`:

```powershell
$srv = "$env:LOCALAPPDATA\Ultron\src\deploy\windows\ultron-service.ps1"

# install (idempotent — replaces existing)
powershell -ExecutionPolicy Bypass -File $srv install

# status
powershell -ExecutionPolicy Bypass -File $srv status

# remove
powershell -ExecutionPolicy Bypass -File $srv uninstall
```

The task runs as the current user with `LogonType=Interactive` and
`RunLevel=Limited`. It restarts up to 3 times on failure (1-minute
gap), has no execution-time limit, and starts when available (catches
up if missed).

## Loopback vs LAN-exposed

By default the scheduled task binds `127.0.0.1` — reachable only from
this machine, no API key required. This matches launchd parity (see
`deploy/launchd/com.openjarvis.plist`).

To expose on your LAN:

```powershell
# 1. Generate an API key. The server REFUSES to bind 0.0.0.0 without one.
$env:OPENJARVIS_API_KEY = (uv run ultron auth generate-key)

# 2. Re-register the task with -ListenHost 0.0.0.0.
powershell -ExecutionPolicy Bypass -File $srv install -ListenHost 0.0.0.0
```

`ultron-service.ps1 install` refuses `-ListenHost 0.0.0.0` if
`$env:OPENJARVIS_API_KEY` is unset — same guard as the systemd unit's
`EnvironmentFile=/etc/openjarvis/env`.

## Parity table

| Concern | systemd | launchd | Windows |
|---------|---------|---------|---------|
| Service definition | `deploy/systemd/openjarvis.service` | `deploy/launchd/com.openjarvis.plist` | `deploy/windows/ultron-service.ps1` (cmdlet-driven) |
| Default bind | `0.0.0.0` (with API key) | `127.0.0.1` (no API key) | `127.0.0.1` (no API key) |
| Restart on failure | `Restart=on-failure RestartSec=5` | `KeepAlive=true` | `RestartCount=3 RestartInterval=PT1M` |
| Auto-start | `multi-user.target` | `RunAtLoad=true` | `AtLogOn` trigger |

## Updating

To pull the latest:

```powershell
cd "$env:LOCALAPPDATA\Ultron\src"
git pull --ff-only
uv sync --extra desktop --group desktop-native
```

Or re-run the installer with `-Force`:

```powershell
irm https://codeWithNitish01.github.io/OpenUltron/install.ps1 | iex
# (then re-run with the file directly, passing -Force)
```

## Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Ultron\src\deploy\windows\ultron-service.ps1" uninstall
Remove-Item -Recurse -Force "$env:LOCALAPPDATA\Ultron"
```

Uninstalling does NOT remove `uv` (it's a separate tool — you may have
other Python projects using it).
