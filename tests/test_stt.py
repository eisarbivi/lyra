"""Tests for STT noise filtering, stop_check abort, hallucination suppression, and language."""

from unittest.mock import MagicMock, patch

import numpy as np

from lyra.stt import SAMPLE_RATE, VoiceRecorder, WhisperSTT


def test_whisper_stt_suppresses_short_hallucinations_and_high_no_speech() -> None:
    stt = WhisperSTT()
    short_audio = np.ones(int(SAMPLE_RATE * 0.8), dtype=np.float32) * 0.1

    fake_mlx = MagicMock()
    fake_mlx.transcribe.return_value = {
        "text": "Terima kasih.",
        "language": "id",
        "segments": [{"no_speech_prob": 0.1}],
    }
    with patch.dict("sys.modules", {"mlx_whisper": fake_mlx}):
        text, _ = stt.transcribe(short_audio)
    assert text == ""

    long_audio = np.ones(int(SAMPLE_RATE * 2.0), dtype=np.float32) * 0.1
    fake_mlx.transcribe.return_value = {
        "text": "Hello world",
        "language": "en",
        "segments": [{"no_speech_prob": 0.85}],
    }
    with patch.dict("sys.modules", {"mlx_whisper": fake_mlx}):
        text2, _ = stt.transcribe(long_audio)
    assert text2 == ""


def test_whisper_stt_cross_checks_english_vs_indonesian() -> None:
    stt = WhisperSTT()
    audio = np.ones(int(SAMPLE_RATE * 2.0), dtype=np.float32) * 0.1

    fake_mlx = MagicMock()
    # Even if Whisper tags a noisy clip as 'id', clear English tokens resolve to 'en'.
    fake_mlx.transcribe.return_value = {
        "text": "What is the weather like today?",
        "language": "id",
        "segments": [{"no_speech_prob": 0.05}],
    }
    with patch.dict("sys.modules", {"mlx_whisper": fake_mlx}):
        text, lang = stt.transcribe(audio, language="auto")
    assert text == "What is the weather like today?"
    assert lang == "en"


def test_voice_recorder_stop_check_and_short_click_rejection() -> None:
    recorder = VoiceRecorder()

    class FakeStream:
        def __init__(self, **kwargs) -> None:
            self.cb = kwargs["callback"]

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

    fake_sd = MagicMock(InputStream=FakeStream)
    with patch.dict("sys.modules", {"sounddevice": fake_sd}):
        out = recorder.record_until_silence(stop_check=lambda: True)
    assert out.size == 0
