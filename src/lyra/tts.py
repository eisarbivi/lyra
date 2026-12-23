"""Bilingual female Text-to-Speech: offline neural (Kokoro EN + Piper ID) with macOS `say` fallback."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import time
from typing import Any, Callable
import urllib.error
import urllib.request
import wave

import numpy as np

from lyra.language import clean_for_speech, normalize_language

_PREFERRED_FEMALE_VOICES: dict[str, list[str]] = {
    "id": [
        "Damayanti (Premium)",
        "Damayanti (Enhanced)",
        "Damayanti",
    ],
    "en": [
        "Zoe (Premium)",
        "Ava (Premium)",
        "Samantha (Enhanced)",
        "Zoe (Enhanced)",
        "Ava (Enhanced)",
        "Samantha",
        "Karen",
        "Tessa",
    ],
}

VOICE_PRESETS: dict[str, dict[str, Any]] = {
    "anime": {
        "en_weights": {"af_bella": 0.50, "af_sky": 0.35, "jf_alpha": 0.15},
        "en_speed": 0.98,
        "en_pitch": 1.07,
        "id_pitch": 1.15,
    },
    "cute": {
        "en_weights": {"af_bella": 0.35, "af_sky": 0.45, "jf_alpha": 0.20},
        "en_speed": 0.95,
        "en_pitch": 1.12,
        "id_pitch": 1.20,
    },
    "natural": {
        "en_weights": {"af_heart": 1.0},
        "en_speed": 1.0,
        "en_pitch": 1.0,
        "id_pitch": 1.0,
    },
}

VALID_VOICE_STYLES = ("anime", "cute", "natural", "mac")

MODEL_URLS: dict[str, list[tuple[str, str]]] = {
    "kokoro_model": [
        (
            "kokoro-v1.0.int8.onnx",
            "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx",
        ),
        (
            "kokoro-v1.0.int8.onnx",
            "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.int8.onnx",
        ),
        (
            "kokoro-v1.0.onnx",
            "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
        ),
        (
            "kokoro-v1.0.onnx",
            "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx",
        ),
    ],
    "kokoro_voices": [
        (
            "voices-v1.0.bin",
            "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
        ),
        (
            "voices-v1.0.bin",
            "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin",
        ),
    ],
    "piper_id_onnx": [
        (
            "id_ID-news_tts-medium.onnx",
            "https://huggingface.co/rhasspy/piper-voices/resolve/main/id/id_ID/news_tts/medium/id_ID-news_tts-medium.onnx",
        ),
    ],
    "piper_id_json": [
        (
            "id_ID-news_tts-medium.onnx.json",
            "https://huggingface.co/rhasspy/piper-voices/resolve/main/id/id_ID/news_tts/medium/id_ID-news_tts-medium.onnx.json",
        ),
    ],
}


def parse_say_voices(output: str) -> dict[str, list[str]]:
    """Parse `say -v '?'` output into a mapping of locale -> list of voice names."""
    voices: dict[str, list[str]] = {}
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line or "#" not in line:
            continue
        left, _ = line.split("#", 1)
        parts = left.strip().rsplit(None, 1)
        if len(parts) != 2:
            continue
        name, locale = parts[0].strip(), parts[1].strip()
        if not name or not locale:
            continue
        voices.setdefault(locale, []).append(name)
    return voices


def pick_best_female_voice(available: dict[str, list[str]], lang: str) -> str:
    """Pick the highest-quality installed female macOS voice for 'en' or 'id'."""
    norm = normalize_language(lang)
    all_names = {name for names in available.values() for name in names}

    for candidate in _PREFERRED_FEMALE_VOICES[norm]:
        if candidate in all_names:
            return candidate

    if norm == "id":
        for locale, names in available.items():
            if locale.lower().startswith("id") and names:
                return names[0]
        return "Damayanti"

    for locale in ("en_US", "en_GB", "en_AU", "en_ZA"):
        if available.get(locale):
            return available[locale][0]
    return "Samantha"


def _find_kokoro_model(voices_dir: Path) -> Path | None:
    for filename in ("kokoro-v1.0.int8.onnx", "kokoro-v1.0.onnx"):
        candidate = voices_dir / filename
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
    return None


def _download_atomic(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "LyraAssistant/0.1"})
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp, part.open("wb") as out:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
        part.replace(dest)
    except Exception:
        if part.exists():
            part.unlink()
        raise


def ensure_neural_voices(
    voices_dir: Path,
    progress_fn: Callable[[str], None] | None = None,
) -> dict[str, Path]:
    """Download missing Kokoro (EN) and Piper (ID) voice files into `voices_dir`."""
    voices_dir.mkdir(parents=True, exist_ok=True)
    resolved: dict[str, Path] = {}

    existing_kokoro = _find_kokoro_model(voices_dir)
    if existing_kokoro is not None:
        resolved["kokoro_model"] = existing_kokoro

    for key, candidates in MODEL_URLS.items():
        if key in resolved:
            continue

        already = next(
            (voices_dir / fname for fname, _ in candidates if (voices_dir / fname).exists() and (voices_dir / fname).stat().st_size > 0),
            None,
        )
        if already is not None:
            resolved[key] = already
            continue

        last_exc: Exception | None = None
        for fname, url in candidates:
            dest = voices_dir / fname
            if progress_fn is not None:
                progress_fn(f"Downloading {fname}...")
            try:
                _download_atomic(url, dest)
                resolved[key] = dest
                last_exc = None
                break
            except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
                last_exc = exc

        if last_exc is not None:
            raise RuntimeError(f"Failed to download {key}: {last_exc}") from last_exc

    return resolved


def _wait_process(
    proc: subprocess.Popen[Any],
    stop_check: Callable[[], bool] | None = None,
    on_tick: Callable[[float], None] | None = None,
) -> bool:
    """Wait for a playback process; returns True if interrupted by stop_check."""
    start_t = time.monotonic()
    try:
        if stop_check is None and on_tick is None:
            proc.wait()
            return False
        while proc.poll() is None:
            if stop_check is not None and stop_check():
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return True
            if on_tick is not None:
                on_tick(time.monotonic() - start_t)
            time.sleep(0.05)
        return False
    except KeyboardInterrupt:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
        raise


def play_pcm_wav(
    samples: np.ndarray,
    sample_rate: int,
    stop_check: Callable[[], bool] | None = None,
    on_level: Callable[[float], None] | None = None,
) -> bool:
    """Write 1D float32 audio [-1, 1] to a temp WAV and play it via macOS `afplay`."""
    if samples.size == 0 or sample_rate <= 0:
        return False

    clipped = np.clip(samples.astype(np.float32), -1.0, 1.0)
    pcm_int16 = (clipped * 32767.0).astype(np.int16)

    fd, tmp_path = tempfile.mkstemp(prefix="lyra_tts_", suffix=".wav")
    os.close(fd)
    try:
        with wave.open(tmp_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(sample_rate))
            wf.writeframes(pcm_int16.tobytes())

        win_samples = max(1, int(sample_rate * 0.05))

        def _tick(elapsed_s: float) -> None:
            if on_level is None:
                return
            idx = int(elapsed_s * sample_rate)
            if idx >= clipped.size:
                on_level(0.0)
                return
            window = clipped[idx : idx + win_samples]
            rms = float(np.sqrt(np.mean(np.square(window)))) if window.size > 0 else 0.0
            on_level(min(1.0, rms * 3.8))

        proc = subprocess.Popen(["afplay", tmp_path])
        return _wait_process(
            proc,
            stop_check=stop_check,
            on_tick=_tick if on_level is not None else None,
        )
    finally:
        if on_level is not None:
            on_level(0.0)
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def blend_kokoro_voices(kokoro: Any, weights: dict[str, float]) -> np.ndarray | str:
    """Blend multiple Kokoro voice embedding vectors, skipping unavailable voice keys."""
    available_vectors: list[tuple[np.ndarray, float]] = []
    for voice_name, weight in weights.items():
        if weight <= 0:
            continue
        try:
            vec = kokoro.get_voice_style(voice_name)
            available_vectors.append((np.asarray(vec, dtype=np.float32), float(weight)))
        except Exception:
            continue

    if not available_vectors:
        return "af_heart"

    total_weight = sum(w for _, w in available_vectors)
    blended = np.zeros_like(available_vectors[0][0], dtype=np.float32)
    for vec, weight in available_vectors:
        blended += vec * (weight / total_weight)
    return blended


class MacTTS:
    """Speaks text aloud in English or Indonesian using female macOS `say` voices."""

    def __init__(
        self,
        rate: int = 185,
        enabled: bool = True,
        voice_overrides: dict[str, str] | None = None,
    ) -> None:
        self.rate = rate
        self.enabled = enabled
        available = self._discover_voices()
        self.voices: dict[str, str] = {
            "en": pick_best_female_voice(available, "en"),
            "id": pick_best_female_voice(available, "id"),
        }
        if voice_overrides:
            for key, val in voice_overrides.items():
                self.voices[normalize_language(key)] = val

    @staticmethod
    def _discover_voices() -> dict[str, list[str]]:
        try:
            proc = subprocess.run(
                ["say", "-v", "?"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                return parse_say_voices(proc.stdout)
        except (OSError, subprocess.SubprocessError):
            pass
        return {}

    def voice_for(self, lang: str) -> str:
        """Return the configured female voice name for a language code."""
        return self.voices[normalize_language(lang)]

    def speak(
        self,
        text: str,
        lang: str = "en",
        stop_check: Callable[[], bool] | None = None,
        on_level: Callable[[float], None] | None = None,
    ) -> bool:
        """Speak cleaned text aloud; Ctrl+C or stop_check interrupts speech cleanly."""
        if not self.enabled:
            return False
        spoken = clean_for_speech(text)
        if not spoken:
            return False

        voice = self.voice_for(lang)
        proc = subprocess.Popen(["say", "-v", voice, "-r", str(self.rate), spoken])

        def _tick(elapsed_s: float) -> None:
            if on_level is not None:
                import math

                level = 0.28 + 0.22 * abs(math.sin(elapsed_s * 7.5))
                on_level(level)

        try:
            return _wait_process(
                proc,
                stop_check=stop_check,
                on_tick=_tick if on_level is not None else None,
            )
        finally:
            if on_level is not None:
                on_level(0.0)


class NeuralTTS:
    """Offline neural TTS (Kokoro EN + Piper ID) with anime pitch presets and MacTTS fallback."""

    def __init__(
        self,
        voices_dir: Path,
        style: str = "anime",
        enabled: bool = True,
        rate: int = 185,
        fallback: MacTTS | None = None,
    ) -> None:
        self.voices_dir = Path(voices_dir)
        self.enabled = enabled
        self.fallback = fallback or MacTTS(rate=rate, enabled=enabled)
        self._style = "anime"
        self.style = style
        self._kokoro: Any | None = None
        self._piper: Any | None = None

    @property
    def style(self) -> str:
        return self._style

    @style.setter
    def style(self, value: str) -> None:
        normalized = value.strip().lower()
        if normalized not in VALID_VOICE_STYLES:
            raise ValueError(f"Unsupported voice style '{value}'. Choose from: {', '.join(VALID_VOICE_STYLES)}")
        self._style = normalized

    def has_en_model(self) -> bool:
        return _find_kokoro_model(self.voices_dir) is not None and (self.voices_dir / "voices-v1.0.bin").exists()

    def has_id_model(self) -> bool:
        return (
            (self.voices_dir / "id_ID-news_tts-medium.onnx").exists()
            and (self.voices_dir / "id_ID-news_tts-medium.onnx.json").exists()
        )

    def describe(self) -> str:
        """Return a concise description of the active voice engine and preset."""
        if self._style == "mac":
            return f"macOS say ({self.fallback.voices['en']} / {self.fallback.voices['id']})"
        en_tag = "Kokoro EN" if self.has_en_model() else f"say:{self.fallback.voices['en']}"
        id_tag = "Piper ID" if self.has_id_model() else f"say:{self.fallback.voices['id']}"
        return f"Neural ({self._style}): {en_tag} + {id_tag}"

    def _load_kokoro(self) -> Any | None:
        if self._kokoro is not None:
            return self._kokoro
        model_path = _find_kokoro_model(self.voices_dir)
        voices_path = self.voices_dir / "voices-v1.0.bin"
        if model_path is None or not voices_path.exists():
            return None
        from kokoro_onnx import Kokoro

        self._kokoro = Kokoro(str(model_path), str(voices_path))
        return self._kokoro

    def _load_piper(self) -> Any | None:
        if self._piper is not None:
            return self._piper
        onnx_path = self.voices_dir / "id_ID-news_tts-medium.onnx"
        json_path = self.voices_dir / "id_ID-news_tts-medium.onnx.json"
        if not onnx_path.exists() or not json_path.exists():
            return None
        from piper import PiperVoice

        self._piper = PiperVoice.load(str(onnx_path), config_path=str(json_path))
        return self._piper

    def synthesize_en(self, text: str) -> tuple[np.ndarray, int]:
        """Synthesize English speech via Kokoro ONNX using the active preset."""
        preset = VOICE_PRESETS.get(self._style, VOICE_PRESETS["anime"])
        kokoro = self._load_kokoro()
        if kokoro is None:
            return np.array([], dtype=np.float32), 0

        voice = blend_kokoro_voices(kokoro, preset["en_weights"])
        samples, sample_rate = kokoro.create(
            text,
            voice=voice,
            speed=float(preset["en_speed"]),
            lang="en-us",
        )
        arr = np.asarray(samples, dtype=np.float32)
        return arr, int(round(sample_rate * float(preset["en_pitch"])))

    def synthesize_id(self, text: str) -> tuple[np.ndarray, int]:
        """Synthesize Indonesian speech via Piper with anime pitch compensation."""
        preset = VOICE_PRESETS.get(self._style, VOICE_PRESETS["anime"])
        piper_voice = self._load_piper()
        if piper_voice is None:
            return np.array([], dtype=np.float32), 0

        from piper import SynthesisConfig

        id_pitch = float(preset["id_pitch"])
        syn_cfg = SynthesisConfig(
            length_scale=id_pitch,
            noise_scale=0.667,
            noise_w_scale=0.8,
        )

        arrays: list[np.ndarray] = []
        base_sr = int(getattr(getattr(piper_voice, "config", None), "sample_rate", 22050))
        for chunk in piper_voice.synthesize(text, syn_config=syn_cfg):
            chunk_sr = getattr(chunk, "sample_rate", None)
            if chunk_sr:
                base_sr = int(chunk_sr)
            float_arr = getattr(chunk, "audio_float_array", None)
            if float_arr is not None:
                arr = np.asarray(float_arr, dtype=np.float32)
                if arr.size > 0:
                    arrays.append(arr)
                continue
            raw_bytes = getattr(chunk, "audio_int16_bytes", b"")
            if raw_bytes:
                int_arr = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                if int_arr.size > 0:
                    arrays.append(int_arr)

        if not arrays:
            return np.array([], dtype=np.float32), 0

        merged = np.concatenate(arrays).astype(np.float32)
        return merged, int(round(base_sr * id_pitch))

    def speak(
        self,
        text: str,
        lang: str = "en",
        stop_check: Callable[[], bool] | None = None,
        on_level: Callable[[float], None] | None = None,
    ) -> bool:
        """Speak cleaned text aloud using offline neural TTS, falling back to MacTTS."""
        if not self.enabled:
            return False
        spoken = clean_for_speech(text)
        if not spoken:
            return False

        norm = normalize_language(lang)
        self.fallback.enabled = self.enabled

        if self._style == "mac":
            return bool(self._speak_fallback(spoken, norm, stop_check=stop_check, on_level=on_level))

        try:
            if norm == "id":
                samples, sr = self.synthesize_id(spoken)
            else:
                samples, sr = self.synthesize_en(spoken)
            if samples.size > 0 and sr > 0:
                if on_level is None:
                    return play_pcm_wav(samples, sr, stop_check=stop_check)
                return play_pcm_wav(samples, sr, stop_check=stop_check, on_level=on_level)
        except KeyboardInterrupt:
            raise
        except Exception:
            pass

        return bool(self._speak_fallback(spoken, norm, stop_check=stop_check, on_level=on_level))

    def _speak_fallback(
        self,
        spoken: str,
        norm: str,
        stop_check: Callable[[], bool] | None = None,
        on_level: Callable[[float], None] | None = None,
    ) -> bool:
        kwargs: dict[str, Any] = {"lang": norm}
        if stop_check is not None:
            kwargs["stop_check"] = stop_check
        if on_level is not None:
            kwargs["on_level"] = on_level
        return bool(self.fallback.speak(spoken, **kwargs))
