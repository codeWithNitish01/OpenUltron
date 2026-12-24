"""What a person would try on a Mac, done for real on GitHub's Macs: talk to Ultron,
look at the orb, drag it, press Esc twice, start at login. They take over the mouse, the
screen and the login items, so they only run there."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import threading
import time
import wave
from types import SimpleNamespace

import pytest

if sys.platform != "darwin" or not os.environ.get("GITHUB_ACTIONS"):
    pytest.skip("takes over a whole Mac: GitHub's only", allow_module_level=True)

import numpy as np
import psutil

from ultron import ultron_desktop as d
from ultron.server import mac_desktop as mac
from ultron.server import pilot_mode


def _until(check, seconds: float):
    end = time.time() + seconds
    while time.time() < end:
        if got := check():
            return got
        time.sleep(0.1)
    return check()


# -- voice -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def ears():
    app = SimpleNamespace(
        s={**d._DEFAULTS, "listening": True},
        hud_listening=False,
        conversing=False,
        states=[],
        asked=[],
    )
    app.set_state = app.states.append
    app.brain = SimpleNamespace(ask=app.asked.append)
    app.mouth = SimpleNamespace(
        speaking=False,
        last_spoke=0.0,
        said=[],
        stop=lambda: None,
        say=lambda _t: None,
        echo=lambda _t: False,
    )
    e = d.Ears(app)
    e.models = e._models()
    return e


def _hear(ears, tmp_path, text: str) -> list[str]:
    """Say *text* with the Mac's own voice into the real wake word and speech code."""
    wav = tmp_path / "said.wav"
    subprocess.run(
        ["/usr/bin/say", "-o", wav, f"--data-format=LEI16@{d.SR}", text], check=True
    )
    with wave.open(str(wav)) as w:
        said = np.frombuffer(w.readframes(w.getnframes()), np.int16)
    assert len(said) > d.SR / 2, "the Mac's voice said nothing"
    quiet = np.random.default_rng(0).integers(-20, 20, d.SR * 3).astype(np.int16)
    sound = np.concatenate([quiet[: d.SR], said, quiet])

    class Mic:
        at = 0

        def read(self, n):
            chunk = sound[self.at : self.at + n]
            self.at += n
            time.sleep(n / d.SR)  # as fast as a real microphone
            if len(chunk) < n:
                ears.restart.set()
                chunk = np.zeros(n, np.int16)
            return chunk.reshape(-1, 1), False

    ears.restart.clear()
    ears.app.asked.clear()
    ears.app.states.clear()
    ears.app.conversing = False
    ears._loop(Mic(), *ears.models)
    time.sleep(0.5)
    return ears.app.asked


def test_its_name_wakes_it_and_it_hears_the_question(ears, tmp_path):
    asked = _hear(ears, tmp_path, "Ultron, what is the capital of France?")
    assert len(asked) == 1 and "capital of france" in asked[0].lower(), asked
    assert "hearing" in ears.app.states and "thinking" in ears.app.states


def test_other_talk_does_not_wake_it(ears, tmp_path):
    assert _hear(ears, tmp_path, "The weather is very nice today.") == []


def test_opens_this_macs_audio_input():
    import sounddevice as sd

    if not any(x["max_input_channels"] for x in sd.query_devices()):
        pytest.skip("this Mac has no audio input")
    with sd.InputStream(
        samplerate=d.SR, channels=1, dtype="int16", blocksize=d.CHUNK
    ) as stream:
        assert stream.read(d.CHUNK)[0].shape == (d.CHUNK, 1)


# -- the orb ---------------------------------------------------------------------------

_ORB = """
import faulthandler, json, sys, threading, time
from types import SimpleNamespace
from ultron import ultron_desktop as d
faulthandler.dump_traceback_later(100, exit=True)
d.report_state = lambda *_: None
d.save_settings = lambda s: print(json.dumps({"dropped": s["widget_pos"]}), flush=True)
d.open_hud = lambda: print(json.dumps({"clicked": True}), flush=True)
d.Mouth = lambda s: SimpleNamespace(stop=lambda: None)
d.list_mics = lambda: []
app = d.UltronApp()
app.ears = None
app.s.update(widget=True, widget_pos=[300, 300])
def boot():
    app.set_state("idle")
    for line in sys.stdin:
        cmd = line.strip()
        if cmd == "quit":
            break
        if cmd == "pilot":
            app.pilot = "clicking 7"
        else:
            app.pilot, app.s["widget"] = "", cmd == "show"
    app.quit(app.icon, None)
app._boot = boot
app.run()
"""


def _shot(tmp_path):
    from PIL import Image

    png = tmp_path / "screen.png"
    subprocess.run(["/usr/sbin/screencapture", "-x", str(png)], check=True)
    img = Image.open(png).convert("RGB")
    return img.resize(mac._screen_size())  # one pixel per point


def test_orb_looks_right_and_can_be_dragged(tmp_path, capsys):
    out: list[dict] = []
    orb = subprocess.Popen(
        [sys.executable, "-c", _ORB],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "OPENJARVIS_HOME": str(tmp_path)},
    )
    threading.Thread(
        target=lambda: out.extend(json.loads(x) for x in orb.stdout), daemon=True
    ).start()

    def tell(cmd):
        orb.stdin.write(cmd + "\n")
        orb.stdin.flush()

    try:
        time.sleep(15)  # drawing all its looks takes a few seconds
        shown = _shot(tmp_path)
        x, y = 348, 348  # its middle
        mac._click(x, y, False, False)
        clicked = _until(lambda: {"clicked": True} in out, 5)
        mac._mouse(1, x, y)
        for i in range(1, 11):
            mac._mouse(6, x + 20 * i, y + 10 * i)  # left button dragged
            time.sleep(0.03)
        time.sleep(0.3)  # a hand rests before it lets go
        mac._mouse(2, x + 200, y + 100)
        dropped = _until(lambda: [o["dropped"] for o in out if "dropped" in o], 5)
        mac._click(x + 200, y + 100, False, True)
        time.sleep(1.5)
        menu = _shot(tmp_path)
        mac.press("escape")
        time.sleep(1)
        tell("hide")
        time.sleep(1.5)
        hidden = _shot(tmp_path)
        tell("pilot")
        time.sleep(1.5)
        pilot = _shot(tmp_path)
        tell("quit")
        assert orb.wait(20) == 0
    finally:
        orb.kill()

    mid = shown.width // 2
    with capsys.disabled():  # the only way to see it: decode these from the log
        for name, img in (
            ("orb", shown.crop((260, 260, 440, 460))),
            ("menu", menu.crop((440, 340, 800, 600))),
            ("pill", pilot.crop(top := (mid - 250, 0, mid + 250, 110))),
        ):
            buf = io.BytesIO()
            img.save(buf, "PNG")
            print(f"\nPICTURE {name} {base64.b64encode(buf.getvalue()).decode()}")

    assert clicked, "a click must open Ultron"
    x, y = dropped[0]  # macOS may merge the last step of a drag into the drop
    assert len(dropped) == 1 and abs(x - 500) <= 20 and abs(y - 400) <= 10
    a, b = (np.asarray(i, int)[300:396, 300:396] for i in (shown, hidden))
    diff = np.abs(a - b).sum(2)
    assert diff[30:66, 30:66].mean() > 15, "the orb is not on screen"
    corners = np.concatenate([diff[:6, :6], diff[:6, -6:]])
    assert corners.mean() < 12, "the corners around the orb are not see-through"
    a, b = (np.asarray(i.crop(top), int) for i in (pilot, hidden))
    assert (np.abs(a - b).sum(2) > 60).sum() > 2000, "Pilot's pill is not on screen"


# -- Pilot's stop switches, login, the HUD window ------------------------------------


def test_esc_twice_stops_pilot_but_once_does_not():
    stop = pilot_mode._Stop()

    def esc():
        for down in (True, False):
            mac.Quartz.CGEventPost(mac.Quartz.kCGHIDEventTap, mac._key_event(53, down))
            time.sleep(0.08)  # as long as a finger

    try:
        esc()
        time.sleep(1.2)
        assert not stop.why
        esc()
        esc()
        assert "Esc twice" in _until(lambda: stop.why, 2)
    finally:
        stop.close()


def test_moving_the_mouse_stops_pilot():
    stop = pilot_mode._Stop()
    try:
        mac._move(200, 200)
        time.sleep(0.2)
        stop.mark()
        assert not stop.moved()
        mac._move(500, 400)
        time.sleep(0.2)
        assert stop.moved() and "moved the mouse" in stop.why
    finally:
        stop.close()


def test_starts_at_login(monkeypatch, tmp_path):
    """macOS itself runs the login entry, through Terminal."""
    ran = tmp_path / "ran"
    launcher = tmp_path / "Start Ultron.command"
    launcher.write_text(f'#!/bin/bash\ntouch "{ran}"\n')
    launcher.chmod(0o755)
    monkeypatch.setattr(d, "MAC_LAUNCHER", launcher)
    me = f"gui/{os.getuid()}"
    terminals = {
        p.pid for p in psutil.process_iter(["name"]) if p.info["name"] == "Terminal"
    }
    d.set_autostart(True)
    try:
        subprocess.run(["launchctl", "bootstrap", me, str(d.AUTOSTART)], check=True)
        assert _until(ran.exists, 40)
    finally:
        subprocess.run(["launchctl", "bootout", f"{me}/{d.AUTOSTART.stem}"])
        d.set_autostart(False)
        for p in psutil.process_iter(["name"]):  # only the Terminal the login opened
            if p.info["name"] == "Terminal" and p.pid not in terminals:
                p.terminate()


def test_hud_window_opens_comes_back_and_reopens(monkeypatch, tmp_path):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<title>Ultron</title>hello")

        def log_message(self, *_a):
            pass

    if not d.EDGE:
        pytest.skip("no Chromium browser here")
    server = HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ULTRON_HUD_PORT", str(server.server_port))
    monkeypatch.setattr(d, "HOME_DIR", tmp_path)
    monkeypatch.setattr(d, "_HUD_PROC", [])
    try:
        d.open_hud()
        assert _until(lambda: d._HUD_PROC, 20)
        pid = d._HUD_PROC[0].pid
        assert _until(lambda: d._raise_mac_hud(pid), 40)
        # mac._apps(), not mac._front(): _front skips Ultron's own windows, the HUD too
        assert _until(lambda: mac._apps()[0][0] == pid, 5)
        mac.press("cmd+w")
        assert _until(lambda: not d._raise_mac_hud(pid), 10), "still has a window"
        d.open_hud()
        assert _until(lambda: d._raise_mac_hud(pid), 20), "did not come back"
    finally:
        server.shutdown()
        for p in d._HUD_PROC:
            p.kill()
