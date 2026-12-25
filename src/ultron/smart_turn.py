"""Did you finish your sentence, or are you only thinking? Smart Turn listens to how the
last words sound, on this PC. Model by Pipecat (BSD-2-Clause), 8 MB, runs on the CPU."""

from __future__ import annotations

import logging

import numpy as np

from ultron import voice_id

log = logging.getLogger("ultron.desktop")

SR = 16000
WINDOW = 8 * SR  # the model always gets 8 s, the words at the end
MODEL = voice_id.DIR / "smart-turn-v3.2-cpu.onnx"
URL = (
    "https://huggingface.co/pipecat-ai/smart-turn-v3/resolve/"
    "f766f81d3cfdf7737ac64aad813d91bbfd56bf93/smart-turn-v3.2-cpu.onnx"
)
SHA256 = "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f"


class SmartTurn:
    def __init__(self) -> None:
        import onnxruntime as ort
        from faster_whisper.feature_extractor import FeatureExtractor

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        # Idle threads sleep instead of spinning: this runs beside speech-to-text.
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self._net = ort.InferenceSession(
            str(MODEL), opts, providers=["CPUExecutionProvider"]
        )
        self._mel = FeatureExtractor(chunk_length=8)

    def finished(self, audio: np.ndarray) -> bool:
        """True when 16 kHz float audio sounds like a complete turn (~0.2 s of work)."""
        audio = audio[-WINDOW:].astype(np.float32)
        audio = np.pad(audio, (WINDOW - len(audio), 0))
        audio = (audio - audio.mean()) / np.sqrt(audio.var() + 1e-7)
        mel = self._mel(audio, padding=0)[None, :, :800].astype(np.float32)
        return float(self._net.run(None, {"input_features": mel})[0].ravel()[0]) > 0.5


def load() -> SmartTurn | None:
    """The model, downloaded on first use. None (then Ultron goes by silence) if it
    can't be had."""
    try:
        if voice_id.fetch(MODEL, URL, SHA256):
            return SmartTurn()
    except Exception:
        log.warning("Smart Turn didn't load", exc_info=True)
    return None
