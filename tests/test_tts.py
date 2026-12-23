"""Tests for macOS female voice selection, offline neural TTS, and audio playback."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import wave

import numpy as np

from lyra.tts import (
    MacTTS,
    NeuralTTS,
    blend_kokoro_voices,
    parse_say_voices,
    pick_best_female_voice,
    play_pcm_wav,
)


SAMPLE_SAY_OUTPUT = """
Albert              en_US    # Hello! My name is Albert.
Damayanti           id_ID    # Halo! Nama saya Damayanti.
Daniel              en_GB    # Hello! My name is Daniel.
Samantha            en_US    # Hello! My name is Samantha.
"""


def test_parse_say_voices() -> None:
    parsed = parse_say_voices(SAMPLE_SAY_OUTPUT)
    assert parsed["id_ID"] == ["Damayanti"]
    assert "Samantha" in parsed["en_US"]
    assert parsed["en_GB"] == ["Daniel"]


def test_pick_best_female_voice_prefers_enhanced_and_premium() -> None:
    base = parse_say_voices(SAMPLE_SAY_OUTPUT)
    assert pick_best_female_voice(base, "en") == "Samantha"
    assert pick_best_female_voice(base, "id") == "Damayanti"

    upgraded = {
        "en_US": ["Samantha", "Samantha (Enhanced)", "Zoe (Premium)"],
        "id_ID": ["Damayanti", "Damayanti (Enhanced)"],
    }
    assert pick_best_female_voice(upgraded, "en") == "Zoe (Premium)"
    assert pick_best_female_voice(upgraded, "id") == "Damayanti (Enhanced)"


def test_mac_tts_speak_invokes_say() -> None:
    with patch("lyra.tts.MacTTS._discover_voices", return_value=parse_say_voices(SAMPLE_SAY_OUTPUT)):
        tts = MacTTS(rate=190, enabled=True)

    mock_proc = MagicMock()
    with patch("lyra.tts.subprocess.Popen", return_value=mock_proc) as mock_popen:
        tts.speak("**Halo** Lyra!", lang="id")

    mock_popen.assert_called_once_with(["say", "-v", "Damayanti", "-r", "190", "Halo Lyra!"])
    mock_proc.wait.assert_called_once()


def test_mac_tts_muted_does_not_spawn() -> None:
    with patch("lyra.tts.MacTTS._discover_voices", return_value={}):
        tts = MacTTS(enabled=False)

    with patch("lyra.tts.subprocess.Popen") as mock_popen:
        tts.speak("Hello!", lang="en")

    mock_popen.assert_not_called()


def test_blend_kokoro_voices_normalizes_and_skips_missing() -> None:
    class FakeKokoro:
        def get_voice_style(self, name: str) -> np.ndarray:
            if name == "af_bella":
                return np.array([1.0, 0.0], dtype=np.float32)
            if name == "af_sky":
                return np.array([0.0, 1.0], dtype=np.float32)
            raise KeyError(name)

    blended = blend_kokoro_voices(FakeKokoro(), {"af_bella": 0.6, "af_sky": 0.2, "jf_alpha": 0.2})
    assert isinstance(blended, np.ndarray)
    np.testing.assert_allclose(blended, np.array([0.75, 0.25], dtype=np.float32))


def test_play_pcm_wav_writes_header_runs_afplay_and_cleans_up() -> None:
    captured_paths: list[str] = []
    observed_sr: list[int] = []

    def fake_popen(cmd: list[str]) -> MagicMock:
        assert cmd[0] == "afplay"
        wav_path = cmd[1]
        captured_paths.append(wav_path)
        with wave.open(wav_path, "rb") as wf:
            observed_sr.append(wf.getframerate())
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
        proc = MagicMock()
        return proc

    samples = np.linspace(-0.5, 0.5, 160, dtype=np.float32)
    with patch("lyra.tts.subprocess.Popen", side_effect=fake_popen):
        play_pcm_wav(samples, 25680)

    assert observed_sr == [25680]
    assert len(captured_paths) == 1
    assert not Path(captured_paths[0]).exists()


def test_neural_tts_routes_en_and_id_and_fallbacks(tmp_path: Path) -> None:
    fallback = MagicMock(spec=MacTTS)
    fallback.voices = {"en": "Samantha", "id": "Damayanti"}
    tts = NeuralTTS(voices_dir=tmp_path, style="anime", enabled=True, fallback=fallback)

    # Missing model files -> graceful fallback to MacTTS
    tts.speak("Hello there", lang="en")
    fallback.speak.assert_called_once_with("Hello there", lang="en")

    # Style="mac" -> direct MacTTS delegation
    fallback.reset_mock()
    tts.style = "mac"
    tts.speak("Halo", lang="id")
    fallback.speak.assert_called_once_with("Halo", lang="id")

    # Mock neural EN (Kokoro) & ID (Piper) synthesis
    tts.style = "anime"
    fake_kokoro = MagicMock()
    fake_kokoro.get_voice_style.return_value = np.ones((4,), dtype=np.float32)
    fake_kokoro.create.return_value = (np.ones(100, dtype=np.float32), 24000)
    tts._kokoro = fake_kokoro

    fake_piper = MagicMock()
    fake_piper.config = SimpleNamespace(sample_rate=22050)
    fake_piper.synthesize.return_value = [
        SimpleNamespace(
            sample_rate=22050,
            audio_float_array=np.ones(80, dtype=np.float32),
            audio_int16_bytes=b"",
        )
    ]
    tts._piper = fake_piper

    with patch("lyra.tts.play_pcm_wav") as mock_play, patch(
        "piper.SynthesisConfig",
        side_effect=lambda **kw: SimpleNamespace(**kw),
    ):
        tts.speak("Hi Lyra", lang="en")
        tts.speak("Halo Lyra", lang="id")

    assert mock_play.call_count == 2
    en_call, id_call = mock_play.call_args_list
    assert en_call.args[1] == int(round(24000 * 1.07))
    assert id_call.args[1] == int(round(22050 * 1.15))
    _, id_kwargs = fake_piper.synthesize.call_args
    assert id_kwargs["syn_config"].length_scale == 1.15


def test_tts_skips_emoji_only_replies(tmp_path: Path) -> None:
    with patch("lyra.tts.MacTTS._discover_voices", return_value=parse_say_voices(SAMPLE_SAY_OUTPUT)):
        mac_tts = MacTTS(enabled=True)

    neural_tts = NeuralTTS(voices_dir=tmp_path, style="anime", enabled=True, fallback=mac_tts)
    neural_tts._kokoro = MagicMock()
    neural_tts._piper = MagicMock()

    with patch("lyra.tts.play_pcm_wav") as mock_play, patch("lyra.tts.subprocess.Popen") as mock_popen:
        neural_tts.speak("😂🔥", lang="en")
        mac_tts.speak("👋✨", lang="id")

    neural_tts._kokoro.create.assert_not_called()
    neural_tts._piper.synthesize.assert_not_called()
    mock_play.assert_not_called()
    mock_popen.assert_not_called()


def test_mac_tts_speak_can_be_interrupted_by_stop_check() -> None:
    with patch("lyra.tts.MacTTS._discover_voices", return_value=parse_say_voices(SAMPLE_SAY_OUTPUT)):
        mac_tts = MacTTS(enabled=True)

    mock_proc = MagicMock()
    mock_proc.poll.return_value = None
    with (
        patch("lyra.tts.subprocess.Popen", return_value=mock_proc),
        patch("lyra.tts.time.sleep"),
    ):
        interrupted = mac_tts.speak("Hello Cylast", lang="en", stop_check=lambda: True)

    assert interrupted is True
    mock_proc.terminate.assert_called_once()
