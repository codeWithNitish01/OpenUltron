"""Ultron ears for Linux: always listening for "Ultron" in pt-BR.

Energy VAD -> faster-whisper (base, multilingual, local) -> wake regex ->
command in the same breath is dispatched directly (no re-listen) ->
POST /v1/ultron/reply -> Edge TTS pt-BR playback via paplay subprocess
(sounddevice output in-process crashed with free(): invalid pointer while
the mic InputStream was open; a child process isolates that).
Mic audio never leaves the PC; only the transcribed sentence goes to the
local server. Disable: systemctl --user stop ultron-voice
"""
from __future__ import annotations

import collections
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

import httpx
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
from ultron import voice_id  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("ultron.voice-linux")

API = "http://127.0.0.1:8000"
SR = 16000
CHUNK = 1280  # 80 ms
VOICE = os.environ.get("ULTRON_VOICE", "pt-BR-AntonioNeural")
_ULTRON = r"(ultron|ultrons|ultran|ultrin|altron|alltron|ul tron|ultra on|old ron|ultrón|outron|ou tron)"
_WAKE_ANY = re.compile(r"\b" + _ULTRON + r"\b", re.I)
_WAKE_PREFIX = re.compile(r"^\W*(ei|hey|oi|ok|okay)?\W*" + _ULTRON + r"\b\W*", re.I)
_STOP = re.compile(r"^\W*(para|pare|espera|silêncio|silencio|cancela|stop)\b\W*$", re.I)
_MUTE_FOREVER = re.compile(
    r"^\W*(fica|ficar|fique) surdo (até|ate) eu (mandar|falar|pedir)( voltar)?\W*$"
    r"|^\W*(fica|ficar|fique) surdo (pra|para) sempre\W*$"
    r"|^\W*(fica|ficar|fique) surdo sem prazo\W*$"
    r"|^\W*desliga (o |os )?(ouvido|ouvidos|escuta|microfone)\W*$"
    r"|^\W*para de (ouvir|escutar) (até|ate) eu (mandar|falar|pedir)\W*$",
    re.I,
)
_MUTE = re.compile(
    r"^\W*(fica|ficar|fique) surdo( por ([\w]+)( minutos?| horas?|h|min))?\W*$"
    r"|^\W*para de (ouvir|escutar)( por ([\w]+)( minutos?| horas?|h|min))?\W*$"
    r"|^\W*silencia( a escuta| o microfone)?( por ([\w]+)( minutos?| horas?|h|min))?\W*$",
    re.I,
)
_NUM_WORDS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "cinco": 5, "dez": 10,
              "quinze": 15, "vinte": 20, "trinta": 30, "quarenta": 40,
              "cinquenta": 50, "sessenta": 60, "noventa": 90}


def _num(word) -> float:
    if not word:
        return 30.0
    word = str(word).lower()
    return float(_NUM_WORDS.get(word) or (int(word) if word.isdigit() else 30))
_HALLUCINATION = re.compile(r"^\W*(obrigado|obrigada|tchau|legendas.*|\.+)\W*$", re.I)
# Sentence-style pt prompt: measured 5/5 exact on synth commands vs 1/5 with a
# bare word list (base int8, beam 1). Keep the example commands he actually says.
_HINTS = (
    "Comandos de voz em português para o assistente Ultron. "
    "Ultron, que horas são? Ultron, abre o Spotify e toca uma música. "
    "Ultron, pausa a música. Ultron, qual o volume do PC? "
    "Ultron, fecha o Chrome. Ultron, liga o modo Pilot. Ultron, fica surdo por trinta minutos. Ultron, fica surdo até eu mandar. Sim, senhor."
)
# Safe fixes for what base actually misheard on his mic (log 20/12 23:11).
_FIXES = [
    (re.compile(r"\bque (aora são|aora|araçam|aracam|a razão|ora são|horas são)\b", re.I), "que horas são"),
    (re.compile(r"\bque oração\b", re.I), "que horas são"),
]


def _fix(text: str) -> str:
    for pat, rep in _FIXES:
        text = pat.sub(rep, text)
    return text


def _play_wav(audio: np.ndarray, rate: int) -> None:
    """Play via paplay/aplay child process; never sounddevice output here."""
    import soundfile as sf

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        path = f.name
    try:
        sf.write(path, audio, rate)
        for cmd in (["paplay", path], ["aplay", "-q", path]):
            try:
                subprocess.run(cmd, timeout=120, check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except Exception:
                continue
        log.warning("No audio player worked (paplay/aplay)")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


class Mouth:
    def __init__(self):
        self.speaking = False
        self.tts_muted = False
        self.last_spoke = 0.0
        self.said: collections.deque = collections.deque(maxlen=8)
        self._lock = threading.Lock()
        self._queue: collections.deque = collections.deque()
        self._qcond = threading.Condition()
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        while True:
            with self._qcond:
                while not self._queue:
                    self._qcond.wait()
                text = self._queue.popleft()
            self._say(text)

    def beep(self) -> None:
        """Instant 'I'm listening' feedback, no TTS round-trip."""
        def _beep() -> None:
            with self._lock:
                self.speaking = True
                try:
                    t = np.arange(int(24000 * 0.12)) / 24000
                    tone = (np.sin(2 * np.pi * 880 * t) * 0.25).astype(np.float32)
                    _play_wav(tone, 24000)
                except Exception:
                    log.warning("Beep failed", exc_info=True)
                finally:
                    self.speaking = False
                    self.last_spoke = time.time()

        threading.Thread(target=_beep, daemon=True).start()

    def say(self, text: str) -> None:
        text = re.sub(r"[*_`#>]", "", text).strip()
        if not text:
            return
        if self.tts_muted:
            log.info("TTS muted (orb menu); not speaking: %s", text[:80])
            return
        with self._qcond:
            self._queue.append(text)
            self._qcond.notify()

    def _say(self, text: str) -> None:
        from ultron import ultron_voice

        with self._lock:
            self.speaking = True
            report_state("speaking")
            self.said.append((time.time(), text))
            try:
                t0 = time.time()
                audio, rate = ultron_voice.synth(text, VOICE)
                log.info("TTS synth %.2fs, playing: %s", time.time() - t0, text[:80])
                _play_wav(audio, rate)
            except Exception:
                log.warning("Speaking failed", exc_info=True)
            finally:
                self.speaking = False
                self.last_spoke = time.time()


_STATE = {"cur": "", "at": 0.0}


def report_state(state: str) -> None:
    """Tell the server (and the orb) what the desktop voice is doing:
    hearing / thinking / speaking / idle. Deduped, fire-and-forget."""
    now = time.time()
    if state == _STATE["cur"] and now - _STATE["at"] < 5:
        return
    _STATE.update(cur=state, at=now)

    def _post():
        try:
            httpx.post(f"{API}/v1/ultron/presence", timeout=2, json={"state": state})
        except Exception:
            pass

    threading.Thread(target=_post, daemon=True).start()


def presence() -> dict:
    try:
        return httpx.get(f"{API}/v1/ultron/presence", timeout=2).json()
    except Exception:
        return {}


class HudGate:
    """Cached HUD-listening flag, polled in the background (1 s)."""

    def __init__(self):
        self.listening = False
        self.muted_until = 0.0
        self.muted_indefinite = False
        self.mouth = None
        threading.Thread(target=self._poll, daemon=True).start()

    @property
    def muted(self) -> bool:
        return self.muted_indefinite or time.time() < self.muted_until

    def _poll(self) -> None:
        while True:
            was, was_muted = self.listening, self.muted
            data = presence()
            self.listening = bool(data.get("hud_listening"))
            self.muted_until = float(data.get("voice_muted_until") or 0)
            self.muted_indefinite = bool(data.get("voice_muted_indefinite"))
            if self.mouth is not None:
                self.mouth.tts_muted = bool(data.get("tts_muted"))
            if self.listening != was:
                log.info(
                    "HUD mic %s: desktop voice %s",
                    "open" if self.listening else "closed",
                    "paused (HUD answers)" if self.listening else "resumed",
                )
            if self.muted != was_muted:
                log.info("Desktop ears %s", "DEAF (muted)" if self.muted else "listening again")
            time.sleep(1)


_ACKS = [
    "Um momento, senhor, vou verificar.",
    "Só um instante, senhor, já confiro.",
    "Deixa eu ver, senhor.",
    "Um segundo, senhor, pesquisando.",
]
_ack_i = [0]


def ask_brain(text: str, mouth: Mouth) -> None:
    """Two-stage answer: if the brain/research takes >0.8 s, speak a short
    ack first (local TTS, cached) so he is never left in silence, then the
    full answer. Instant commands return before the ack fires."""
    t0 = time.time()
    report_state("thinking")
    done = threading.Event()
    box: dict = {}

    def _work() -> None:
        box["reply"] = _brain_reply(text)
        done.set()

    threading.Thread(target=_work, daemon=True).start()
    if not done.wait(0.8):
        ack = _ACKS[_ack_i[0] % len(_ACKS)]
        _ack_i[0] += 1
        log.info("Ack (%.2fs, brain still working): %s", time.time() - t0, ack)
        mouth.say(ack)
        done.wait(180)
    reply = box.get("reply") or "Desculpa, senhor, não consegui falar com meu cérebro agora."
    log.info("Reply (%.2fs): %s", time.time() - t0, reply[:200])
    mouth.say(reply)


def _brain_reply(text: str) -> str:
    t0 = time.time()
    try:
        r = httpx.post(
            f"{API}/v1/ultron/reply",
            timeout=180,
            json={
                "conversation_id": "voice-linux",
                "source": "desktop",
                "messages": [{"role": "user", "content": text}],
            },
        )
        r.raise_for_status()
        data = r.json()
        if data.get("duplicate"):
            log.info("Duplicate of a HUD command; desktop stays silent")
            return ""
        reply = (data.get("text") or "").strip()
    except Exception:
        log.warning("Brain request failed", exc_info=True)
        reply = "Desculpa, senhor, não consegui falar com meu cérebro agora."
    return reply


class Ears:
    def __init__(self):
        from faster_whisper import WhisperModel

        self.stt = WhisperModel(
            os.environ.get("ULTRON_VOICE_STT", "base"),
            device="cpu",
            compute_type="int8",
            cpu_threads=int(os.environ.get("ULTRON_VOICE_THREADS", "4")),
        )
        self.mouth = Mouth()
        self.hud = HudGate()
        self.hud.mouth = self.mouth
        self.conversing_until = 0.0
        # Preload local TTS so the first spoken reply is not late.
        def _warm_tts():
            try:
                from ultron import ultron_voice
                ultron_voice.synth("Pronto, senhor.", VOICE)
                for _ack in _ACKS:
                    ultron_voice.synth(_ack, VOICE)
            except Exception:
                pass
        threading.Thread(target=_warm_tts, daemon=True).start()

    def transcribe(self, audio: np.ndarray) -> str:
        t0 = time.time()
        segs, _ = self.stt.transcribe(
            audio,
            language="pt",
            beam_size=1,
            vad_filter=True,
            initial_prompt=_HINTS,
            hotwords="Ultron",
            without_timestamps=True,
            temperature=0.0,
            condition_on_previous_text=False,
        )
        text = _fix(" ".join(seg.text for seg in segs).strip())
        log.info("STT %.2fs audio -> %.2fs: %r", len(audio) / SR, time.time() - t0, text[:100])
        return text

    def dispatch(self, text: str, audio: np.ndarray) -> bool:
        """Voice-ID gate + send command to the brain. True if dispatched."""
        text = text.strip(" ,.")
        if not text or _HALLUCINATION.match(text):
            return False
        try:
            if not voice_id.is_owner(audio):
                log.info("Ignored: not the owner's voice")
                return False
        except Exception:
            pass  # voice id is convenience, fail open
        if self.hud.listening:
            # The HUD heard this too and answers there; one voice only.
            log.info("HUD is listening; desktop does not answer: %s", text[:80])
            self.conversing_until = 0.0
            return True
        if _STOP.match(text):
            self.conversing_until = 0.0
            return True
        if _MUTE_FOREVER.match(text):
            self.conversing_until = 0.0
            try:
                r = httpx.post(f"{API}/v1/ultron/voice/mute", timeout=5,
                               json={"indefinite": True})
                msg = r.json().get("text") or ""
            except Exception:
                msg = "Fico surdo até o senhor mandar voltar, senhor."
            self.hud.muted_indefinite = True
            log.info("Muted by voice indefinitely (toggle)")
            self.mouth.say(msg)
            return True
        mute = _MUTE.match(text)
        if mute:
            num = mute.group(3) or mute.group(6) or mute.group(10)
            unit = mute.group(4) or mute.group(7) or mute.group(11) or ""
            minutes = _num(num) * (60 if unit.startswith("h") else 1)
            self.conversing_until = 0.0
            try:
                r = httpx.post(f"{API}/v1/ultron/voice/mute", timeout=5,
                               json={"minutes": minutes})
                msg = r.json().get("text") or ""
                self.hud.muted_until = float(r.json().get("voice_muted_until") or 0)
            except Exception:
                self.hud.muted_until = time.time() + minutes * 60
                msg = f"Fico surdo por {round(minutes)} minutos, senhor."
            log.info("Muted by voice for %.0f min", minutes)
            self.mouth.say(msg)
            return True
        self.conversing_until = time.time() + 8
        threading.Thread(target=ask_brain, args=(text, self.mouth), daemon=True).start()
        return True

    def hear(self, stream, frames, noise, wake_word: bool) -> None:
        """Record one utterance (wake said alone, or follow-up) and dispatch."""
        report_state("hearing")
        start = last_voice = time.time()
        voiced = bool(frames)
        while time.time() - start < 20:
            chunk = stream.read(CHUNK)[0][:, 0]
            frames.append(chunk)
            if float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) > max(noise * 2.5, 400):
                last_voice, voiced = time.time(), True
            if voiced and time.time() - last_voice > 0.55:
                break
            if not voiced and time.time() - start > 5:
                if wake_word:
                    self.conversing_until = time.time() + 8
                return
        audio = np.concatenate(frames).astype(np.float32) / 32768.0
        text = _WAKE_PREFIX.sub("", self.transcribe(audio)).strip(" ,.")
        log.info("Heard: %s", text[:200])
        if not self.dispatch(text, audio) and wake_word:
            self.mouth.beep()
            self.conversing_until = time.time() + 8

    def run(self) -> None:
        import sounddevice as sd

        voice_id.ensure_model()
        log.info("Ears ready (pt-BR), listening for 'Ultron'")
        while True:
            try:
                # device="pulse": capture through PipeWire/PulseAudio so the
                # mic is SHARED with Chrome etc. The ALSA default opened
                # /dev/snd/pcmC0D0c exclusively and starved the browser.
                with sd.InputStream(
                    samplerate=SR, channels=1, dtype="int16", blocksize=CHUNK,
                    device=os.environ.get("ULTRON_MIC_DEVICE", "pulse"),
                ) as stream:
                    log.info("Listening on shared mic (pulse)")
                    self._loop(stream)
            except Exception:
                log.warning("Microphone error; retrying in 5 s", exc_info=True)
                time.sleep(5)
                try:
                    sd._terminate()
                    sd._initialize()
                except Exception:
                    pass

    def _loop(self, stream) -> None:
        noise = 300.0
        pre: collections.deque = collections.deque(maxlen=3)
        while True:
            chunk = stream.read(CHUNK)[0][:, 0]
            if self.hud.muted:
                # Deaf mode: discard audio, never transcribe/wake.
                self.conversing_until = 0.0
                pre.clear()
                continue
            if self.hud.listening:
                # HUD mic open: it owns the conversation. Don't even
                # transcribe here (saves CPU and kills the double voice).
                self.conversing_until = 0.0
                pre.clear()
                continue
            if self.mouth.speaking or time.time() - self.mouth.last_spoke < 0.4:
                pre.clear()
                continue
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            follow = time.time() < self.conversing_until
            loud = level > max(noise * 3, 500)
            if follow and loud:
                self.hear(stream, [*pre, chunk], noise, wake_word=False)
                pre.clear()
            elif loud:
                # Capture the whole breath (wake + command), up to ~3 s,
                # ending after ~320 ms of quiet.
                frames, quiet, peak = [chunk], 0, level
                while len(frames) < 38 and quiet < 3:
                    c = stream.read(CHUNK)[0][:, 0]
                    frames.append(c)
                    lv = float(np.sqrt(np.mean(c.astype(np.float32) ** 2)))
                    peak = max(peak, lv)
                    quiet = quiet + 1 if lv < max(noise * 1.8, 250) else 0
                audio = np.concatenate([*pre, *frames]).astype(np.float32) / 32768.0
                audio = np.concatenate([audio, np.zeros(SR // 12, np.float32)])
                heard = self.transcribe(audio)
                log.info("Burst %.2fs peak %.0f noise %.0f: %r", len(audio) / SR, peak, noise, heard[:80])
                frames = [*pre, *frames]
                pre.clear()
                if not heard:
                    noise = min(max(noise, peak * 0.4), 6000.0)
                if _WAKE_ANY.search(heard):
                    command = _WAKE_PREFIX.sub("", heard).strip(" ,.")
                    if len(command.split()) >= 2:
                        # Command came in the same breath: use it now,
                        # do not make him repeat it.
                        log.info("Wake + command: %s", command[:200])
                        if not self.dispatch(command, audio):
                            self.mouth.beep()
                            self.conversing_until = time.time() + 8
                    else:
                        log.info("Wake word alone; beep + listen")
                        self.mouth.beep()
                        time.sleep(0.3)  # let the beep finish, don't record it
                        self.hear(stream, [], noise, wake_word=True)
            else:
                pre.append(chunk)
                noise = noise * 0.98 + level * 0.02


if __name__ == "__main__":
    Ears().run()
