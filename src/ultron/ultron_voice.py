"""Ultron's voice: a deep Edge neural voice plus a metallic, layered effect.

Used by the desktop app, the HUD (/v1/ultron/speak) and Telegram voice notes.
ponytail: plain numpy/scipy filters (comb + doubling + ring mod), no DSP library.
Tune with ULTRON_VOICE / ULTRON_PITCH / ULTRON_FX (0 = clean, 1 = default, 2 = heavy).
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import threading

import numpy as np

VOICE = os.environ.get("ULTRON_VOICE", "en-US-ChristopherNeural")
PITCH = os.environ.get("ULTRON_PITCH", "-12Hz")
RATE = os.environ.get("ULTRON_RATE", "-6%")
# Hindi (Devanagari) read by an English voice comes out mangled: it gets a Hindi voice.
HINDI_VOICE = os.environ.get("ULTRON_HINDI_VOICE", "hi-IN-MadhurNeural")
# Hindi in Latin letters ("haan sir, koi aur baat") too: the model often writes it that
# way, and the Hindi voice reads it far better (Whisper check: 0.97 vs 0.78 match).
# ponytail: a word list, not a language model; grow it from what Ultron actually says.
_HINGLISH = set(
    "hai hain tha thi nahi nahin kya kyun kyon haan aur toh bhi abhi kuch koi baat kar karo "
    "karna karenge karunga raha rahi rahe gaya gayi bolo batao theek thik accha acha aap tum "
    "mujhe aapka aapki aapko kaise kaisa kab kahan yeh woh mein ka ki ke ko se ne lekin "
    "kyunki bahut zyada thoda thodi chahiye sakta sakte hoga hogi baad pehle aaj kal".split()
)


def is_hindi(text: str) -> bool:
    """Devanagari, or mostly Hindi words written in Latin letters."""
    if re.search("[\u0900-\u097f]", text):
        return True
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(w in _HINGLISH for w in words)
    return hits >= 2 and hits >= 0.25 * len(words)


def fx(audio: np.ndarray, sr: int, amount: float | None = None) -> np.ndarray:
    """Metallic resonance + a second, slightly late voice + a faint digital buzz."""
    from scipy.signal import butter, lfilter

    k = float(os.environ.get("ULTRON_FX", "1")) if amount is None else amount
    x = audio.mean(axis=1) if audio.ndim > 1 else audio
    x = x.astype(np.float32)
    if k <= 0:
        return x
    d = int(sr * 0.0085)  # ~118 Hz comb = hollow metal-mask ring
    a = np.zeros(d + 1)
    a[0], a[d] = 1.0, -0.5
    comb = lfilter([1.0], a, x)
    late = np.concatenate([np.zeros(int(sr * 0.021), np.float32), x])[
        : len(x)
    ]  # layered "many voices"
    b, a2 = butter(2, 260 / (sr / 2))
    low = lfilter(b, a2, x)
    t = np.arange(len(x)) / sr
    ring = x * np.sin(2 * np.pi * 46 * t)
    y = x + k * (0.32 * comb + 0.28 * late + 0.55 * low + 0.12 * ring)
    peak = float(np.max(np.abs(y))) or 1.0
    return (y / peak * 0.9).astype(np.float32)


def warm() -> None:
    """Import the voice libraries in the background so the first reply isn't late.

    scipy.signal alone took ~40 s to import on a busy PC, and the HUD waited on
    it before speaking the first sentence after every server start.
    """

    def load() -> None:
        import edge_tts  # noqa: F401
        import scipy.signal  # noqa: F401
        import soundfile  # noqa: F401

        _piper_synth("Pronto, senhor.")  # load local voice now, not on first reply
        for phrase in ("Pronto, senhor.", "Sim, senhor?", "Modo Pilot ligado, senhor.",
                       "Modo Pilot desligado, senhor."):
            try:
                synth(phrase)
            except Exception:
                pass

    threading.Thread(target=load, name="ultron-voice-warm", daemon=True).start()


_SYNTH_CACHE: dict[tuple, tuple[np.ndarray, int]] = {}

# Local Piper voice (pt-BR): synth ~0.3 s on his i5 vs ~1.2 s for Edge TTS
# round-trip. ULTRON_TTS=edge forces the cloud voice; default is piper when
# the voice file exists, Edge otherwise/on failure.
_PIPER = None
_PIPER_PATH = os.path.expanduser(
    os.environ.get("ULTRON_PIPER_VOICE", "~/.local/share/piper/pt_BR-faber-medium.onnx")
)


def _piper_synth(text: str) -> tuple[np.ndarray, int] | None:
    global _PIPER
    if os.environ.get("ULTRON_TTS", "piper").lower() == "edge":
        return None
    if not os.path.exists(_PIPER_PATH):
        return None
    try:
        if _PIPER is None:
            from piper import PiperVoice

            _PIPER = PiperVoice.load(_PIPER_PATH)
        chunks = list(_PIPER.synthesize(text))
        if not chunks:
            return None
        sr = chunks[0].sample_rate
        audio = np.concatenate(
            [np.frombuffer(c.audio_int16_bytes, dtype=np.int16) for c in chunks]
        ).astype(np.float32) / 32768.0
        return audio, sr
    except Exception:
        return None


def synth(text: str, voice: str | None = None) -> tuple[np.ndarray, int]:
    """Text -> (mono float32 audio with the Ultron effect, sample rate). Needs internet (Edge TTS).

    Short repeated phrases ("Pronto, senhor.") are cached: Edge TTS costs
    ~1.1 s even for 15 chars, every single time."""
    import edge_tts
    import soundfile as sf

    resolved = HINDI_VOICE if is_hindi(text) else voice or VOICE
    key = (text, resolved, RATE, PITCH, os.environ.get("ULTRON_FX", "1"),
           os.environ.get("ULTRON_TTS", "piper"))
    if len(text) <= 120 and key in _SYNTH_CACHE:
        return _SYNTH_CACHE[key]

    if not is_hindi(text):
        local = _piper_synth(text)
        if local is not None:
            data, sr = local
            out = (fx(data, sr), sr)
            if len(text) <= 120:
                if len(_SYNTH_CACHE) >= 50:
                    _SYNTH_CACHE.pop(next(iter(_SYNTH_CACHE)))
                _SYNTH_CACHE[key] = out
            return out

    async def grab() -> bytes:
        buf = b""
        async for chunk in edge_tts.Communicate(
            text,
            HINDI_VOICE if is_hindi(text) else voice or VOICE,
            rate=RATE,
            pitch=PITCH,
        ).stream():
            if chunk["type"] == "audio":
                buf += chunk["data"]
        return buf

    data, sr = sf.read(io.BytesIO(asyncio.run(grab())), dtype="float32")
    out = (fx(data, sr), sr)
    if len(text) <= 120:
        if len(_SYNTH_CACHE) >= 50:
            _SYNTH_CACHE.pop(next(iter(_SYNTH_CACHE)))
        _SYNTH_CACHE[key] = out
    return out


def wav_bytes(
    audio: np.ndarray, sr: int, fmt: str = "WAV", subtype: str | None = None
) -> bytes:
    import soundfile as sf

    out = io.BytesIO()
    sf.write(out, audio, sr, format=fmt, subtype=subtype)
    return out.getvalue()


if __name__ == "__main__":
    import sys

    sr = 24000
    tone = np.sin(2 * np.pi * 220 * np.arange(sr) / sr).astype(np.float32) * 0.5
    y = fx(tone, sr)
    assert (
        y.shape == tone.shape and np.max(np.abs(y)) <= 0.91 and not np.allclose(y, tone)
    )
    assert np.allclose(fx(tone, sr, 0), tone)
    assert is_hindi("Haan, sir, Vishal sir ne kiya hai. Koi aur baat?")
    assert is_hindi(
        "Aaj Hyderabad mein clear sky hai, temperature 23.7°C aur feels like 24.9°C."
    )
    assert is_hindi("नमस्ते सर")
    assert not is_hindi("It's 12:26 AM. Your latest email is from GitHub.")
    assert not is_hindi("Open my email and read the latest message to me.")
    print("ultron fx ok")
    if len(sys.argv) > 1:  # python -m ultron.ultron_voice out.wav "text"
        a, r = synth(
            sys.argv[2] if len(sys.argv) > 2 else "I am Ultron. How can I help, sir?"
        )
        open(sys.argv[1], "wb").write(wav_bytes(a, r))
        print("wrote", sys.argv[1])
