"""Tests for Antigravity delegation glow state and simplified OverlayBridge."""

import io
from pathlib import Path
from unittest.mock import MagicMock, patch

from lyra.overlay import OverlayBridge
from lyra.tools import ToolExecutor


def test_overlay_bridge_commands_and_clean_stop(tmp_path: Path) -> None:
    fake_bin = tmp_path / "lyra-overlay"
    fake_bin.write_text("", encoding="utf-8")

    fake_stdin = io.StringIO()
    fake_proc = MagicMock()
    fake_proc.stdin = fake_stdin
    fake_proc.poll.return_value = None

    bridge = OverlayBridge(
        enabled=True,
        binary_path=fake_bin,
        popen_fn=lambda *a, **kw: fake_proc,
    )
    assert bridge.start() is True
    assert bridge.is_running is True

    with bridge.control_context():
        pass
    bridge.set_mode("listen")
    bridge.stop()

    sent = fake_stdin.getvalue().splitlines()
    assert sent == ["glow control", "glow off", "glow listen", "quit"]


def test_control_glow_callback_fires_for_agy_only(tmp_path: Path) -> None:
    glow_events: list[bool] = []
    executor = ToolExecutor(
        memory_file=tmp_path / "mem.txt",
        confirm_fn=lambda n, a: True,
        on_control_state=glow_events.append,
    )

    assert "Remembered:" in executor.execute("remember_fact", {"fact": "Cylast likes tea"})
    assert glow_events == []

    with patch("lyra.tools.subprocess.Popen", side_effect=RuntimeError("boom")):
        err = executor.execute("delegate_to_antigravity", {"task": "Run build"})
    assert "boom" in err
    assert glow_events == [True, False]
