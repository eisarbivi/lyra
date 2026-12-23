"""Offline bilingual Speech-to-Text via sounddevice + mlx-whisper (no ffmpeg required)."""

from __future__ import annotations

from pathlib import Path
import queue
import time
from typing import Callable
import numpy as np

from lyra.language import detect_language, normalize_language

SAMPLE_RATE = 16000
CHANNELS = 1
BLOCK_MS = 50

_SILENCE_HALLUCINATIONS = {
    ".",
    "..",
    "...",
    "you",
    "thank you",
    "thank you.",
    "thanks for watching",
    "thanks for watching.",
    "subscribe",
    "terima kasih",
    "terima kasih.",
    "terima kasih telah menonton",
    "terima kasih sudah menonton",
}


def download_stt_model(model_name: str = "mlx-community/whisper-small-mlx") -> Path:
    """Pre-download the offline Whisper STT model into the local HuggingFace cache."""
    from huggingface_hub import snapshot_download

    return Path(snapshot_download(repo_id=model_name))


class VoiceRecorder:
    """Captures microphone audio at 16 kHz mono float32 with adaptive silence & noise filtering."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, channels: int = CHANNELS) -> None:
        self.sample_rate = sample_rate
        self.channels = channels

    def record_until_silence(
        self,
        silence_duration: float = 1.2,
        max_duration: float = 30.0,
        start_timeout: float = 12.0,
        energy_threshold: float = 0.015,
        min_speech_duration: float = 0.35,
        min_peak: float = 0.025,
        stop_check: Callable[[], bool] | None = None,
        on_level: Callable[[float], None] | None = None,
    ) -> np.ndarray:
        """Record speech until trailing silence, max duration, or stop_check; returns empty if noise."""
        import sounddevice as sd

        block_size = int(self.sample_rate * BLOCK_MS / 1000)
        audio_queue: queue.Queue[np.ndarray] = queue.Queue()

        def _callback(indata: np.ndarray, frames: int, time_info: object, status: object) -> None:
            del frames, time_info, status
            audio_queue.put(indata[:, 0].copy())

        chunks: list[np.ndarray] = []
        ambient_samples: list[float] = []
        speech_started = False
        active_blocks = 0
        peak_amp = 0.0
        last_speech_time = time.monotonic()
        start_time = last_speech_time
        calibration_end = start_time + 0.3

        with sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="float32",
            blocksize=block_size,
            callback=_callback,
        ):
            try:
                while True:
                    if stop_check is not None and stop_check():
                        return np.array([], dtype=np.float32)

                    now = time.monotonic()
                    if not speech_started and (now - start_time) >= start_timeout:
                        return np.array([], dtype=np.float32)
                    if (now - start_time) >= max_duration:
                        break

                    try:
                        block = audio_queue.get(timeout=0.05)
                    except queue.Empty:
                        continue

                    rms = float(np.sqrt(np.mean(np.square(block))))
                    if on_level is not None:
                        on_level(min(1.0, rms * 14.0))
                    if now < calibration_end:
                        ambient_samples.append(rms)
                        chunks.append(block)
                        continue

                    ambient_rms = float(np.median(ambient_samples)) if ambient_samples else 0.0
                    dynamic_threshold = max(energy_threshold, ambient_rms * 2.5)

                    if rms >= dynamic_threshold:
                        speech_started = True
                        active_blocks += 1
                        peak_amp = max(peak_amp, float(np.max(np.abs(block))))
                        last_speech_time = now
                        chunks.append(block)
                    elif speech_started:
                        chunks.append(block)
                        if (now - last_speech_time) >= silence_duration:
                            break
                    else:
                        chunks.append(block)
                        if len(chunks) > 5:
                            chunks.pop(0)
            except KeyboardInterrupt:
                if not speech_started:
                    return np.array([], dtype=np.float32)
            finally:
                if on_level is not None:
                    on_level(0.0)

        active_duration = active_blocks * BLOCK_MS / 1000.0
        if (
            not speech_started
            or not chunks
            or active_duration < min_speech_duration
            or peak_amp < min_peak
        ):
            return np.array([], dtype=np.float32)
        return np.concatenate(chunks).astype(np.float32)


class WhisperSTT:
    """Lazy-loaded Apple Silicon Whisper STT supporting English and Indonesian."""

    def __init__(self, model_name: str = "mlx-community/whisper-small-mlx") -> None:
        self.model_name = model_name

    def transcribe(self, audio: np.ndarray, language: str = "auto") -> tuple[str, str]:
        """Transcribe 16 kHz float32 audio directly without ffmpeg, filtering hallucinations."""
        if audio.size == 0:
            return "", "en"

        import mlx_whisper

        kwargs: dict[str, object] = {
            "path_or_hf_repo": self.model_name,
            "fp16": True,
            "condition_on_previous_text": False,
            "no_speech_threshold": 0.6,
        }
        if language in ("en", "id"):
            kwargs["language"] = language

        result = mlx_whisper.transcribe(audio.astype(np.float32), **kwargs)
        segments = result.get("segments") or []
        if segments and all(float(seg.get("no_speech_prob", 0.0)) > 0.65 for seg in segments):
            return "", "en"

        text = str(result.get("text", "")).strip()
        if not text:
            return "", "en"

        duration_s = audio.size / float(SAMPLE_RATE)
        if duration_s < 1.4 and text.lower() in _SILENCE_HALLUCINATIONS:
            return "", "en"

        whisper_lang = normalize_language(result.get("language"))
        if language in ("en", "id"):
            detected = language
        else:
            detected = detect_language(text, fallback=whisper_lang)
        return text, detected
