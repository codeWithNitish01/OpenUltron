#!/usr/bin/env python3
"""Orb flutuante do OpenUltron no Debian/KDE/X11 (PySide6) — menu vivo.

- Estados visuais reais (presence do servidor, reportado pelo voice_linux):
  ouvindo = respira/pulsa verde, pensando = anel girando roxo,
  falando = pulsa no ritmo da fala, surdo = cinza apagado (sem texto),
  parado = discreto respirando devagar, erro = vermelho.
- Clique (esquerdo ou direito) abre MENU em pt: ficar surdo/voltar a ouvir,
  ligar/desligar Pilot, abrir painel, que horas são (fala), silenciar a voz
  dele, reiniciar Ultron, fechar orb. Clique duplo abre o painel direto.
  Arrastar move (posição salva).
- Tooltip ao passar o mouse mostra o estado atual em pt.
- CPU baixa: animação 20 fps só em estado ativo; parado, 4 fps.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import shutil
import subprocess
import webbrowser
from pathlib import Path

ALPHA = {"idle": 0.9, "follow": 1.0, "hearing": 1.0, "thinking": 1.0,
         "speaking": 1.0, "paused": 0.55, "error": 0.9, "starting": 0.6}
ACTIVE = ("hearing", "thinking", "speaking", "follow")
LOOK = {"follow": "hearing", "starting": "idle", "paused": "idle"}
KNOWN_STATES = frozenset(ALPHA)
STATE_PT = {
    "idle": "parado, ouvindo o 'Ultron'",
    "follow": "ouvindo você",
    "hearing": "ouvindo você",
    "thinking": "pensando…",
    "speaking": "falando",
    "paused": "SURDO (não está ouvindo)",
    "error": "sem contato com o servidor",
    "starting": "ligando…",
}
TINT = {  # cor do PRÓPRIO orb por estado: (cor, força base)
    "hearing": ("#2ee66b", 0.38), "follow": ("#2ee66b", 0.38),
    "thinking": ("#a855f7", 0.50), "speaking": ("#ff5a2e", 0.42),
    "error": ("#ff3b2e", 0.55), "idle": ("#7c3aed", 0.12),
    "paused": ("#666666", 0.75), "starting": ("#7c3aed", 0.25),
}


def look_for(state: str) -> str:
    return LOOK.get(state, state if state in KNOWN_STATES else "idle")


def alpha_for(state: str) -> float:
    return ALPHA.get(state, ALPHA["idle"])


def parse_presence(payload: bytes | str) -> str:
    try:
        data = json.loads(payload)
        state = str(data.get("state", "idle")).strip().lower()[:20]
    except (ValueError, AttributeError, TypeError):
        return "idle"
    return state if state in KNOWN_STATES else "idle"


MAX_PRESENCE_BYTES = 65536
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def validate_loopback_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"URL scheme must be http/https: {url!r}")
    if (parsed.hostname or "") not in LOOPBACK_HOSTS:
        raise ValueError(f"URL host must be loopback: {url!r}")
    if parsed.username or parsed.password:
        raise ValueError("URL must not embed credentials")
    return url.rstrip("/")


def default_orb_dir() -> Path:
    here = Path(__file__).resolve()
    candidates = [
        Path.home() / "OpenUltron" / "src/ultron/widget_orb",
        here.parents[2] / "src/ultron/widget_orb",
        Path.cwd() / "src/ultron/widget_orb",
        here.parent / "widget_orb",
    ]
    for cand in candidates:
        if (cand / "idle.webp").is_file():
            return cand
    return candidates[0]


def fetch_presence(api: str, timeout: float = 1.5) -> dict | None:
    try:
        url = validate_loopback_url(api) + "/v1/ultron/presence"
        with urllib.request.urlopen(url, timeout=timeout) as r:
            data = json.loads(r.read(MAX_PRESENCE_BYTES))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def fetch_state(api: str, timeout: float = 1.5) -> str | None:
    data = fetch_presence(api, timeout)
    if data is None:
        return None
    if data.get("voice_muted"):
        return "paused"
    return parse_presence(json.dumps(data))


def post_json(api: str, path: str, body: dict) -> dict:
    try:
        req = urllib.request.Request(
            validate_loopback_url(api) + path,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read(MAX_PRESENCE_BYTES) or b"{}")
    except Exception:
        return {}


def toggle_mute(api: str) -> None:
    """Toggle deaf/listening with no expiry (server flips the state)."""
    post_json(api, "/v1/ultron/voice/mute", {"toggle": True})


def mute_30(api: str) -> None:
    post_json(api, "/v1/ultron/voice/mute", {"minutes": 30})


class StateTracker:
    def __init__(self, failures_before_error: int = 5) -> None:
        self.state = "starting"
        self.failures = 0
        self.failures_before_error = failures_before_error

    def update(self, polled: str | None) -> str:
        if polled is None:
            self.failures += 1
            if self.failures >= self.failures_before_error:
                self.state = "error"
        else:
            self.failures = 0
            self.state = polled
        return self.state


def open_panel(hud_url):
    exe = shutil.which("ultron-app") or str(Path.home() / ".local/bin/ultron-app")
    if Path(exe).exists():
        subprocess.Popen([exe], start_new_session=True, env={**os.environ, "WEBKIT_DISABLE_DMABUF_RENDERER": "1"},
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(hud_url)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenUltron orb para KDE/X11")
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--hud", default="http://127.0.0.1:5173/ultron?app=1")
    ap.add_argument("--size", type=int, default=96)
    ap.add_argument("--orb-dir", default=str(default_orb_dir()))
    ap.add_argument("--poll-ms", type=int, default=500)
    args = ap.parse_args(argv)
    try:
        args.api = validate_loopback_url(args.api)
        validate_loopback_url(args.hud)
    except ValueError as exc:
        ap.error(str(exc))
    if not (Path(args.orb_dir) / "idle.webp").is_file():
        print(f"orb frames não achados em {args.orb_dir}", file=sys.stderr)
        return 2

    from PySide6.QtCore import QPoint, Qt, QTimer, Signal
    from PySide6.QtGui import QAction, QColor, QMovie, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QGraphicsColorizeEffect, QLabel, QMenu, QSystemTrayIcon, QWidget

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    class Orb(QWidget):
        polled = Signal(object)  # dict | None

        def __init__(self) -> None:
            super().__init__(
                None,
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool,
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.size_px = args.size
            self.resize(self.size_px, self.size_px)
            self.label = QLabel(self)
            self.label.setGeometry(0, 0, self.size_px, self.size_px)
            self.label.setScaledContents(True)
            self._tint = QGraphicsColorizeEffect(self.label)
            self.label.setGraphicsEffect(self._tint)
            self.tracker = StateTracker()
            self.movie: QMovie | None = None
            self.shown_look: str | None = None
            self.presence: dict = {}
            self._press: QPoint | None = None
            self._moved = False
            self._t0 = time.monotonic()
            self._restore_pos()
            self._anim = QTimer(self)
            self._anim.timeout.connect(self._tick)
            self._anim.start(250)
            self._apply_state("starting")
            self._poll_stop = threading.Event()
            self.polled.connect(self._on_polled)
            threading.Thread(target=self._poll_loop, daemon=True).start()

        # -- estado ---------------------------------------------------------
        def _poll_loop(self) -> None:
            while not self._poll_stop.is_set():
                self.polled.emit(fetch_presence(args.api))
                self._poll_stop.wait(max(args.poll_ms, 100) / 1000)

        def _on_polled(self, data) -> None:
            if isinstance(data, dict):
                self.presence = data
                state = "paused" if data.get("voice_muted") else parse_presence(json.dumps(data))
            else:
                state = None
            self._apply_state(self.tracker.update(state))

        def closeEvent(self, event) -> None:
            self._poll_stop.set()
            super().closeEvent(event)

        def _apply_state(self, state: str) -> None:
            self.setWindowOpacity(alpha_for(state))
            color, strength = TINT.get(state, TINT["idle"])
            self._tint.setColor(QColor(color))
            self._tint.setStrength(strength)
            self.setToolTip(f"Ultron: {STATE_PT.get(state, state)}\nClique: menu · clique duplo: painel")
            # animação rápida só em estado ativo (CPU baixa parado)
            self._anim.setInterval(50 if state in ACTIVE else 250)
            self.update()
            look = look_for(state)
            if look == self.shown_look:
                return
            self.shown_look = look
            if self.movie is not None:
                self.movie.stop()
            self.movie = QMovie(str(Path(args.orb_dir) / f"{look}.webp"))
            self.movie.setScaledSize(self.label.size())
            self.label.setMovie(self.movie)
            self.movie.start()

        def _tick(self) -> None:
            # pulso: escala do orb conforme o estado
            t = time.monotonic() - self._t0
            state = self.tracker.state
            if state in ("hearing", "follow"):
                scale = 1 + 0.05 * math.sin(t * 2 * math.pi * 1.2)      # respira
            elif state == "speaking":
                scale = 1 + 0.06 * abs(math.sin(t * 2 * math.pi * 2.6))  # ritmo da fala
            elif state == "thinking":
                scale = 1 + 0.03 * math.sin(t * 2 * math.pi * 2.0)
            elif state == "paused":
                scale = 0.96
            else:
                scale = 1 + 0.015 * math.sin(t * 2 * math.pi * 0.25)     # parado, discreto
            color, base = TINT.get(state, TINT["idle"])
            if state in ("hearing", "follow"):
                self._tint.setStrength(base + 0.18 * math.sin(t * 2 * math.pi * 1.2))
            elif state == "speaking":
                self._tint.setStrength(base + 0.25 * abs(math.sin(t * 2 * math.pi * 2.6)))
            elif state == "thinking":
                self._tint.setStrength(base + 0.20 * math.sin(t * 2 * math.pi * 2.0))
            s = round(self.size_px * scale)
            if s != getattr(self, "_last_s", None):
                self._last_s = s
                off = (self.size_px - s) // 2
                self.label.setGeometry(off, off, s, s)
                if self.movie is not None:
                    self.movie.setScaledSize(self.label.size())
            self.update()

        # -- ações do menu ----------------------------------------------------
        def _bg(self, fn) -> None:
            threading.Thread(target=fn, daemon=True).start()

        def _say_time(self) -> None:
            def work():
                r = post_json(args.api, "/v1/ultron/reply", {
                    "conversation_id": "orb", "source": "desktop",
                    "messages": [{"role": "user", "content": "que horas são?"}],
                })
                # a resposta volta no chat; fala pelo endpoint de voz do HUD
                # não toca aqui — usa o mouth desktop via reply de voz:
                # mais simples: pede pro cérebro e deixa o HUD/voz falar.
                # Fallback: paplay do WAV sintetizado.
                text = (r.get("text") or "").strip()
                if not text:
                    return
                try:
                    req = urllib.request.Request(
                        validate_loopback_url(args.api) + "/v1/ultron/speak",
                        data=json.dumps({"text": text}).encode(),
                        headers={"Content-Type": "application/json"}, method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        wav = resp.read()
                    proc = subprocess.Popen(["paplay", "--raw=0", "/dev/stdin"],
                                            stdin=subprocess.PIPE)
                    proc.communicate(wav)
                except Exception:
                    pass
            self._bg(work)

        def _restart(self) -> None:
            self._bg(lambda: subprocess.run(
                ["systemctl", "--user", "restart", "ultron-server", "ultron-voice"],
                timeout=30))

        def menu(self) -> QMenu:
            d = self.presence
            menu = QMenu(self)
            head = menu.addAction(f"Ultron: {STATE_PT.get(self.tracker.state, '')}")
            head.setEnabled(False)
            menu.addSeparator()
            menu.addAction(
                "Voltar a ouvir" if d.get("voice_muted") else "Ficar surdo (sem prazo)",
                lambda: self._bg(lambda: toggle_mute(args.api)))
            if not d.get("voice_muted"):
                menu.addAction(
                    "Ficar surdo (30 min)",
                    lambda: self._bg(lambda: mute_30(args.api)))
            menu.addAction(
                "Desligar Pilot" if d.get("pilot_on") else "Ligar Pilot",
                lambda: self._bg(lambda: post_json(
                    args.api, f"/v1/ultron/pilot?on={'false' if d.get('pilot_on') else 'true'}", {})))
            menu.addAction("Abrir painel", lambda: open_panel(args.hud))
            menu.addAction("Que horas são? (fala)", self._say_time)
            menu.addAction(
                "Desilenciar a voz dele" if d.get("tts_muted") else "Silenciar a voz dele",
                lambda: self._bg(lambda: post_json(
                    args.api, "/v1/ultron/voice/tts-mute", {"on": not d.get("tts_muted")})))
            menu.addSeparator()
            menu.addAction("Reiniciar Ultron", self._restart)
            menu.addAction("Esconder orb", self.hide)
            menu.addAction("Fechar orb", app.quit)
            return menu

        # -- interação --------------------------------------------------------
        def mousePressEvent(self, e) -> None:
            if e.button() == Qt.MouseButton.LeftButton:
                self._press = e.globalPosition().toPoint() - self.pos()
                self._moved = False
            elif e.button() == Qt.MouseButton.RightButton:
                self.menu().exec(e.globalPosition().toPoint())

        def mouseMoveEvent(self, e) -> None:
            if self._press is not None:
                target = e.globalPosition().toPoint() - self._press
                if (target - self.pos()).manhattanLength() > 4:
                    self._moved = True
                if self._moved:
                    self.move(target)

        def mouseReleaseEvent(self, e) -> None:
            if e.button() == Qt.MouseButton.LeftButton and self._press is not None:
                if self._moved:
                    self._save_pos()
                else:
                    self.menu().exec(e.globalPosition().toPoint())
                self._press = None

        def mouseDoubleClickEvent(self, e) -> None:
            open_panel(args.hud)

        # -- posição ------------------------------------------------------------
        def _pos_file(self) -> Path:
            base = Path.home() / ".config" / "openultron"
            base.mkdir(parents=True, exist_ok=True)
            return base / "orb-pos.json"

        def _restore_pos(self) -> None:
            try:
                x, y = json.loads(self._pos_file().read_text())["widget_pos"]
                screen = app.primaryScreen().availableGeometry()
                x = min(max(int(x), screen.left()), screen.right() - self.width())
                y = min(max(int(y), screen.top()), screen.bottom() - self.height())
                self.move(x, y)
            except Exception:
                screen = app.primaryScreen().availableGeometry()
                self.move(screen.right() - self.width() - 24,
                          screen.bottom() - self.height() - 24)

        def _save_pos(self) -> None:
            try:
                pos_file = self._pos_file()
                if pos_file.is_symlink():
                    return
                tmp = pos_file.with_suffix(".tmp")
                tmp.write_text(json.dumps({"widget_pos": [self.x(), self.y()]}))
                os.replace(tmp, pos_file)
            except OSError:
                pass

    orb = Orb()
    orb.show()

    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(QPixmap(str(Path(args.orb_dir) / "idle.webp")), app)
        tray.setContextMenu(orb.menu())
        tray.setToolTip("Ultron — clique no orb pro menu")
        tray.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
