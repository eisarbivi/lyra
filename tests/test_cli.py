"""Tests for Lyra CLI formatting, pixel logo, and turn stats."""

from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
from rich.console import Console

from lyra.agent import LyraAgent
from lyra.cli import (
    _run_live_conversation,
    build_lyra_logo,
    format_cwd,
    render_header,
)
from lyra.config import LyraConfig
from lyra.tools import ToolExecutor
from lyra.tts import MacTTS, NeuralTTS


def test_format_cwd() -> None:
    home = Path.home()
    assert format_cwd(home) == "~"
    assert format_cwd(home / "lyra") == "~/lyra"
    assert format_cwd(Path("/tmp")) == str(Path("/tmp").resolve())


def test_build_lyra_logo_has_five_rows() -> None:
    rows = build_lyra_logo()
    assert len(rows) == 5
    for row in rows:
        assert len(row.plain) == 12  # 6 double-space pixel cells


def test_render_header_outputs_antigravity_style_layout(tmp_path: Path) -> None:
    buf = StringIO()
    test_console = Console(file=buf, width=100, force_terminal=False)
    cfg = LyraConfig(model="qwen2.5:7b", voices_dir=tmp_path)
    fallback = MagicMock(spec=MacTTS)
    fallback.voices = {"en": "Samantha", "id": "Damayanti"}
    tts = NeuralTTS(voices_dir=tmp_path, style="anime", fallback=fallback)

    render_header(test_console, cfg, tts)
    output = buf.getvalue()
    assert "Lyra CLI" in output
    assert "Cylast (qwen2.5:7b · Local)" in output
    assert "Neural (anime):" in output


def test_agent_records_elapsed_and_eval_count_stats(tmp_path: Path) -> None:
    class StatsClient:
        def chat(self, model: str, messages: list[dict], tools: list[dict]) -> dict:
            del model, messages, tools
            return {
                "message": {"content": "Hey Cylast!", "tool_calls": []},
                "eval_count": 42,
            }

    cfg = LyraConfig(memory_file=tmp_path / "mem.txt")
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    agent = LyraAgent(config=cfg, executor=executor, client=StatsClient())

    reply, _ = agent.chat("Hi Lyra")
    assert reply == "Hey Cylast!"
    assert agent.last_stats["tokens"] == 42
    assert isinstance(agent.last_stats["elapsed_s"], float)


def test_live_conversation_exits_on_first_enter_during_recording(tmp_path: Path) -> None:
    cfg = LyraConfig(memory_file=tmp_path / "mem.txt", voices_dir=tmp_path)
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    agent = MagicMock(spec=LyraAgent)
    stt = MagicMock()
    tts = MagicMock(spec=NeuralTTS)
    overlay = MagicMock()
    recorder = MagicMock()

    # Simulate _enter_pressed returning True once inside record_until_silence, then False.
    enter_states = iter([False, True, False, False, False])

    def _record_until_silence(start_timeout: float = 15.0, stop_check=None):
        del start_timeout
        assert stop_check is not None
        assert stop_check() is True
        return np.array([], dtype=np.float32)

    recorder.record_until_silence.side_effect = _record_until_silence

    live_active = [False]
    live_stop_requested = [False]

    with (
        patch("lyra.cli._enter_pressed", side_effect=lambda: next(enter_states, False)),
        patch("lyra.cli._drain_stdin"),
        patch("lyra.cli.play_chime"),
    ):
        _run_live_conversation(
            config=cfg,
            agent=agent,
            executor=executor,
            recorder=recorder,
            stt=stt,
            tts=tts,
            overlay=overlay,
            last_lang=["en"],
            active_display=[None],
            live_active=live_active,
            live_stop_requested=live_stop_requested,
        )

    assert recorder.record_until_silence.call_count == 1
    stt.transcribe.assert_not_called()
    assert live_active[0] is False
    assert live_stop_requested[0] is False


def test_live_conversation_exits_when_enter_pressed_during_tts(tmp_path: Path) -> None:
    class ReplyAgent:
        last_stats = {"elapsed_s": 0.1, "step_elapsed_s": 0.1, "tokens": 5, "thought": ""}

        def chat(
            self,
            text: str,
            input_lang: str | None = None,
            on_tool_event=None,
            on_thinking=None,
            on_step_thought=None,
        ):
            del text, input_lang, on_tool_event, on_thinking, on_step_thought
            return "Sure!", "en"

    cfg = LyraConfig(memory_file=tmp_path / "mem.txt", voices_dir=tmp_path)
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    stt = MagicMock()
    stt.transcribe.return_value = ("hello lyra", "en")
    tts = MagicMock(spec=NeuralTTS)
    overlay = MagicMock()
    recorder = MagicMock()
    recorder.record_until_silence.return_value = np.ones(1600, dtype=np.float32)

    enter_pressed_during_tts = [False]

    def _speak(text: str, lang: str = "en", stop_check=None) -> bool:
        del text, lang
        enter_pressed_during_tts[0] = True
        assert stop_check is not None
        assert stop_check() is True
        return True

    tts.speak.side_effect = _speak

    live_active = [False]
    live_stop_requested = [False]

    with (
        patch("lyra.cli._enter_pressed", side_effect=lambda: enter_pressed_during_tts[0]),
        patch("lyra.cli._drain_stdin"),
        patch("lyra.cli.play_chime"),
    ):
        _run_live_conversation(
            config=cfg,
            agent=ReplyAgent(),  # type: ignore[arg-type]
            executor=executor,
            recorder=recorder,
            stt=stt,
            tts=tts,
            overlay=overlay,
            last_lang=["en"],
            active_display=[None],
            live_active=live_active,
            live_stop_requested=live_stop_requested,
        )

    assert recorder.record_until_silence.call_count == 1
    assert stt.transcribe.call_count == 1
    assert tts.speak.call_count == 1
    assert live_active[0] is False
    assert live_stop_requested[0] is False
