---
title: PC Voice Assistant & Agent Setup
description: Official non-interactive setup path for the Ultron PC voice assistant and HUD
search:
  boost: 3
---

# PC Voice Assistant & Agent-Driven Setup

This guide provides the official, self-contained setup path for running OpenUltron's PC voice assistant (desktop orb, wake word, speech-to-text, text-to-speech, and HUD). Every step uses non-interactive commands so both developers and automated setup agents can execute them directly from this repository without relying on third-party setup guides.

---

## Prerequisites

| Component | Requirement | Notes |
|---|---|---|
| OS | Windows 10/11 (full orb + PC tools), macOS, or Linux | Server, CLI, and browser HUD run on all three OSes |
| Python | 3.11 – 3.13 | Python 3.14 is unsupported (`requires-python = ">=3.11,<3.14"`) |
| `uv` | Latest | Python package and virtual-environment manager |
| Node.js | 22+ | Required for the HUD frontend (and optional OmniRoute) |
| Ollama | Latest (optional if using cloud) | Local fallback model and local screen-reading vision model |
| Rust toolchain | Stable (optional) | Required only when adding `--group desktop-native` |

---

## 1. Clone the repository

```bash
git clone https://github.com/codeWithNitish01/OpenUltron.git
cd OpenUltron
```

---

## 2. Install Python and frontend dependencies

Install the voice assistant, desktop server, and browser extras using the committed lockfile:

```bash
uv sync --locked --extra desktop --extra voice --extra ultron-desktop --extra browser
```

If Rust (and MSVC Build Tools on Windows) is installed and you want the native Rust extension (`openjarvis_rust`):

```bash
uv sync --locked --extra desktop --extra voice --extra ultron-desktop --extra browser --group desktop-native
```

Install the HUD frontend dependencies:

```bash
cd frontend
npm ci
cd ..
```

---

## 3. Configure local inference (Ollama)

Start Ollama and pull the default local fallback model:

```bash
ollama pull qwen3.5:2b
```

Initialize Ultron configuration non-interactively (no prompts, no telemetry opt-in):

```bash
uv run ultron init --engine ollama --no-download --no-analytics --force
```

---

## 4. Optional: configure OmniRoute free cloud routing

If you want faster cloud responses with automatic local Ollama fallback:

1. Install OmniRoute and bind it to loopback only (`127.0.0.1:20128`):

   ```bash
   npm install -g omniroute
   OMNIROUTE_SERVER_HOST=127.0.0.1 omniroute --no-open
   ```

2. Open `http://127.0.0.1:20128`, add your NVIDIA (`nvapi-...`) and/or OpenRouter (`sk-or-...`) keys, and create a combo named `ultron-free`.
3. Create `~/.openjarvis/cloud-keys.env` (Windows: `%USERPROFILE%\.openjarvis\cloud-keys.env`) outside the repository:

   ```ini
   NVIDIA_API_KEY=nvapi-xxxxxxxx
   OPENROUTER_API_KEY=sk-or-xxxxxxxx
   OMNIROUTE_LOCAL_FALLBACK=qwen3.5:2b
   ```

4. Set `default_model = "ultron-free"` under `[intelligence]` in `~/.openjarvis/config.toml`.

---

## 5. Verify installation

Run the diagnostic check:

```bash
uv run ultron doctor
```

Start the API server on loopback and check its health endpoint:

```bash
uv run ultron serve --host 127.0.0.1 --port 8000
```

In another shell:

```bash
curl -fsS http://127.0.0.1:8000/health
```

---

## 6. Launch the voice assistant

- **Windows desktop orb + tray + HUD**:

  ```powershell
  .venv\Scripts\pythonw.exe -m ultron.ultron_desktop --open
  ```

  Or double-click `Start Ultron.cmd` in the repository root.

- **Any OS (API server + browser HUD)**:

  ```bash
  uv run ultron gui
  ```

  Then open `http://localhost:5173/ultron`.

---

## Tray icon missing / hide tray icon

On Windows the tray icon is controlled by the `"tray_icon"` key in
`%USERPROFILE%\.openjarvis\desktop.json` (default `true`):

- **Tray icon missing**: check that the file contains `"tray_icon": true`. Then
  quit and restart Ultron from `Start Ultron.cmd`. The desktop log at
  `%USERPROFILE%\.openjarvis\desktop.log` says whether the tray icon started,
  was disabled in settings (`tray_icon=false`), or failed to start.
- **Hide the tray icon**: uncheck **Tray icon** in the tray menu, or set
  `"tray_icon": false` in `desktop.json` and restart. The orb, HUD window and
  voice wake word keep running; the orb still changes colour as Ultron listens
  and speaks.
- **Quit with the tray icon hidden**: right-click the orb and choose **Quit
  Ultron**. The orb's menu has the same **Show tray icon** entry, and it has to
  be there while the floating widget is hidden, so one of the two is always on
  screen. Ultron keeps the tray icon on if you hide the widget first, and shows
  the widget if it starts with neither.

---

## Security defaults

- **Loopback-only binding**: Ultron binds `127.0.0.1` by default and refuses non-loopback binds without `OPENJARVIS_API_KEY`.
- **Confirmation gates**: Destructive PC actions, outbound email sends, and risky browser clicks require explicit user confirmation before execution.
- **Secret redaction**: API keys, tokens, and credentials are redacted before tool output reaches a cloud model or action log.
- **Non-interactive Windows installer**: Automated environments on Windows can also invoke `deploy/windows/install.ps1 -SkipService` (or set `$env:OPENJARVIS_SKIP_SERVICE = '1'`).
