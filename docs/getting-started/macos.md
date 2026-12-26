# macOS Install

```bash
curl -fsSL https://codeWithNitish01.github.io/OpenUltron/install.sh | bash
```

Works on Intel and Apple Silicon. The installer auto-detects your CPU/GPU.

## Prerequisites

If you've never run `git` or `curl` on this Mac, macOS will prompt you to install the Xcode Command Line Tools the first time you run them. Accept the prompt; that gives you both.

If you'd rather pre-install:

```bash
xcode-select --install
```

## Apple Silicon notes

- The installer picks `mlx` as the recommended engine via the standard hardware-detect path, but the foreground default is still Ollama for compatibility. Switch later with `ultron init --force` and pick `mlx` if you've installed `mlx-lm`.
- Unified memory is reported as "VRAM" by the installer — that's intentional; on Apple Silicon, system RAM is what GPU-accelerated models can use.

## Desktop app: orb, voice and Pilot

From a clone of the repository:

```bash
uv sync --inexact --extra desktop --extra voice --extra ultron-desktop --extra browser --group desktop-native
cd frontend && npx -y npm@11.19.0 install && cd ..
```

Then double-click `Start Ultron.command`. You get a menu bar icon, the floating orb and the Ultron window.

macOS asks before an app may listen, look or click. Allow these in **System Settings → Privacy & Security**, for the app that starts Ultron (**Terminal**, when you double-click the file), then quit Ultron and start it again:

| Permission | Needed for |
|---|---|
| Microphone | Voice and the wake word |
| Accessibility | Pilot, typing, clicking, media keys, moving windows |
| Screen Recording | "What's on my screen", and Pilot reading the screen |

Pilot's own browser uses Edge, Chrome or Brave if you have one. With only Safari, install Playwright's:

```bash
.venv/bin/playwright install chromium
```

**"mis-aligned LINKEDIT string pool"**: macOS 27 refuses the native extension built by older checkouts. Run the `uv sync` line above again to rebuild it.

## See also

- [Full installer reference](install.md)
