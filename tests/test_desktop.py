"""Tests for Lyra Desktop HTTP/SSE server, session controller, and audio levels."""

import io
import json
from pathlib import Path
import threading
import time
from unittest.mock import MagicMock, patch

import numpy as np

from lyra.config import LyraConfig
from lyra.desktop_server import DesktopSession, _make_handler
from lyra.stt import VoiceRecorder
from lyra.tools import ToolExecutor
from lyra.tts import NeuralTTS, play_pcm_wav


def _make_session(tmp_path: Path, reply_text: str = "Hello Cylast!") -> DesktopSession:
    class StubAgent:
        last_stats = {"elapsed_s": 0.4, "step_elapsed_s": 0.4, "tokens": 12, "thought": "Quick check"}

        def __init__(self) -> None:
            self.reset_called = False

        def reset(self) -> None:
            self.reset_called = True

        def chat(
            self,
            user_text: str,
            input_lang: str | None = None,
            on_tool_event=None,
            on_thinking=None,
            on_step_thought=None,
        ):
            del input_lang, on_tool_event
            if on_thinking:
                on_thinking("Quick ")
                on_thinking("check")
            if on_step_thought and "tool" in user_text:
                on_step_thought(0.2, "Pre-tool thought")
            return reply_text, "en"

    cfg = LyraConfig(memory_file=tmp_path / "mem.txt", voices_dir=tmp_path, mute=True)
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    tts = MagicMock(spec=NeuralTTS)
    tts.enabled = False
    tts.style = "anime"
    recorder = MagicMock(spec=VoiceRecorder)
    stt = MagicMock()
    overlay = MagicMock()
    return DesktopSession(
        config=cfg,
        overlay_enabled=False,
        agent=StubAgent(),  # type: ignore[arg-type]
        executor=executor,
        tts=tts,
        recorder=recorder,
        stt=stt,
        overlay=overlay,
    )


def test_desktop_session_chat_lifecycle_and_agy_events(tmp_path: Path) -> None:
    session = _make_session(tmp_path)
    sub = session.subscribe()

    session._run_chat_turn("Hi Lyra", None)
    assert len(session.messages) == 2
    assert session.messages[0]["content"] == "Hi Lyra"
    assert session.messages[1]["content"] == "Hello Cylast!"
    assert session.messages[1]["trace"][-1]["kind"] == "thought"
    assert session.state == "idle"

    events = []
    while not sub.empty():
        events.append(sub.get_nowait())

    names = [name for name, _ in events]
    assert "user_message" in names
    assert "thinking_delta" in names
    assert "assistant_message" in names

    # Simulate agy trace events transitioning state & trace items
    session._active_trace = []
    session._on_agy_event("switch", "gemini-4-hydrogen-medium · lyra")
    assert session.state == "agy"
    session._on_agy_event("thinking", "Inspecting code")
    session._on_agy_event(
        "thought_done",
        json.dumps({"duration_s": 1.4, "thought": "Inspecting code", "thinking_tokens": 20}),
    )
    session._on_agy_event("step_start", json.dumps({"step_type": "run_command", "detail": "pytest"}))
    session._on_agy_event(
        "step_done",
        json.dumps({"step_type": "run_command", "detail": "pytest", "ok": True, "error": ""}),
    )
    session._on_agy_event("done", "ok")
    assert session.state == "thinking"
    assert [t["verb"] for t in session._active_trace if t["kind"] == "action"] == [
        "Using Antigravity CLI...",
        "Ran",
    ]


def test_desktop_session_permission_resolution(tmp_path: Path) -> None:
    session = _make_session(tmp_path)
    sub = session.subscribe()

    result_holder: list[bool] = []

    def _run_confirm() -> None:
        allowed = session._confirm_tool(
            "delegate_to_antigravity", {"task": "Refactor module"}
        )
        result_holder.append(allowed)

    t = threading.Thread(target=_run_confirm, daemon=True)
    t.start()

    req_id = None
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            ev_name, ev_data = sub.get(timeout=0.2)
        except Exception:
            continue
        if ev_name == "permission_request":
            req_id = ev_data["request_id"]
            break

    assert req_id is not None
    assert session.resolve_permission(req_id, "allow_session") is True
    t.join(timeout=2.0)

    assert result_holder == [True]
    assert session.executor.auto_approve_session is True


def _dispatch_http(
    handler_cls,
    raw_request: bytes,
) -> tuple[int, bytes]:
    """Drive BaseHTTPRequestHandler directly over in-memory BytesIO buffers."""
    class _FakeSocket:
        def __init__(self, data: bytes) -> None:
            self._r = io.BytesIO(data)
            self._w = io.BytesIO()

        def makefile(self, mode: str, *args, **kwargs):
            del args, kwargs
            return self._r if "r" in mode else self._w

        def sendall(self, data: bytes) -> None:
            self._w.write(data)

        def close(self) -> None:
            pass

    sock = _FakeSocket(raw_request)
    server = MagicMock()
    handler_cls(sock, ("127.0.0.1", 55555), server)
    raw_resp = sock._w.getvalue()
    head, _, body = raw_resp.partition(b"\r\n\r\n")
    status_line = head.splitlines()[0].decode("ascii")
    status_code = int(status_line.split()[1])
    return status_code, body


def test_desktop_http_server_auth_and_endpoints(tmp_path: Path) -> None:
    session = _make_session(tmp_path)
    server_stub = MagicMock()
    server_stub.session = session
    server_stub.token = "secret-test-token"
    handler_cls = _make_handler(server_stub)

    # Unauthorized request must fail with 401
    status, _ = _dispatch_http(
        handler_cls,
        b"GET /api/state HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
    )
    assert status == 401

    # Authorized index HTML injects token
    status, body = _dispatch_http(
        handler_cls,
        b"GET /?token=secret-test-token HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
    )
    html = body.decode("utf-8")
    assert status == 200
    assert "secret-test-token" in html
    assert 'id="orb-canvas"' in html

    # Assets serve cleanly & match purple-pink acrylic holographic spec
    status, css_body = _dispatch_http(
        handler_cls,
        b"GET /assets/styles.css HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
    )
    assert status == 200
    css_text = css_body.decode("utf-8")
    assert "fractalNoise" in css_text
    assert "#a855f7" in css_text
    assert "#ec4899" in css_text

    status, js_body = _dispatch_http(
        handler_cls,
        b"GET /assets/app.js HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
    )
    assert status == 200
    js_text = js_body.decode("utf-8")
    assert "OrbVisualizer" in js_text
    assert "_buildNeuralNodes" in js_text
    assert "startDrag" in js_text
    assert "companion_dock" in js_text
    assert "resizeBubble" in js_text
    assert "setMode" in js_text
    assert "[168, 85, 247]" in js_text
    assert "[236, 72, 153]" in js_text

    status, html_body = _dispatch_http(
        handler_cls,
        b"GET /?token=secret-test-token HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
    )
    assert status == 200
    html_text = html_body.decode("utf-8")
    assert 'id="bubble-panel"' in html_text
    assert 'data-mode="expanded"' in html_text

    # Settings POST updates config
    payload = json.dumps({"think": True, "language": "id"}).encode("utf-8")
    req = (
        f"POST /api/settings HTTP/1.1\r\n"
        f"Host: 127.0.0.1\r\n"
        f"X-Lyra-Token: secret-test-token\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n\r\n"
    ).encode("ascii") + payload
    status, resp_body = _dispatch_http(handler_cls, req)
    assert status == 200
    updated = json.loads(resp_body.decode("utf-8"))
    assert updated["think"] is True
    assert updated["language"] == "id"


def test_desktop_session_emits_companion_dock_on_open_app(tmp_path: Path) -> None:
    class OpenAppAgent:
        last_stats = {"elapsed_s": 0.2, "step_elapsed_s": 0.2, "tokens": 6, "thought": ""}

        def reset(self) -> None:
            pass

        def chat(self, user_text: str, input_lang=None, on_tool_event=None, on_thinking=None, on_step_thought=None):
            del user_text, input_lang, on_thinking, on_step_thought
            if on_tool_event:
                on_tool_event("open_app", {"app_name": "Safari"}, "Opened Safari.")
                on_tool_event(
                    "safari_control",
                    {"action": "open_tabs", "urls": ["github.com"]},
                    "Opened 1 tab(s) in Safari: https://github.com",
                )
                on_tool_event(
                    "whatsapp_send",
                    {"recipient": "Mom", "message": "Hi"},
                    "Sent WhatsApp message to Mom.",
                )
            return "Done.", "en"

    cfg = LyraConfig(memory_file=tmp_path / "mem.txt", voices_dir=tmp_path, mute=True)
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    tts = MagicMock(spec=NeuralTTS)
    tts.enabled = False
    tts.style = "anime"
    session = DesktopSession(
        config=cfg,
        overlay_enabled=False,
        agent=OpenAppAgent(),  # type: ignore[arg-type]
        executor=executor,
        tts=tts,
        recorder=MagicMock(spec=VoiceRecorder),
        stt=MagicMock(),
        overlay=MagicMock(),
    )
    sub = session.subscribe()
    session._run_chat_turn("Open Safari", None)

    events = []
    while not sub.empty():
        events.append(sub.get_nowait())

    dock_events = [data for name, data in events if name == "companion_dock"]
    assert dock_events == [
        {"reason": "open_app", "target": "Safari"},
        {"reason": "safari_control", "target": "Safari"},
        {"reason": "whatsapp_send", "target": "WhatsApp"},
    ]


def test_audio_level_callbacks_on_recorder_and_tts(tmp_path: Path) -> None:
    del tmp_path
    levels: list[float] = []

    class FakeInputStream:
        def __init__(self, *, callback, blocksize, **kwargs) -> None:
            del kwargs
            self._cb = callback
            self._bs = blocksize

        def __enter__(self):
            loud = np.full((self._bs, 1), 0.1, dtype=np.float32)
            self._cb(loud, self._bs, None, None)
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            del exc_type, exc, tb

    recorder = VoiceRecorder()
    checks = iter([False, True])
    with patch("sounddevice.InputStream", side_effect=lambda **kw: FakeInputStream(**kw)):
        recorder.record_until_silence(stop_check=lambda: next(checks, True), on_level=levels.append)

    assert any(val > 0.5 for val in levels)
    assert levels[-1] == 0.0

    tts_levels: list[float] = []
    fake_proc = MagicMock()
    fake_proc.poll.side_effect = [None, 0]
    with patch("lyra.tts.subprocess.Popen", return_value=fake_proc):
        samples = np.full(4000, 0.25, dtype=np.float32)
        play_pcm_wav(samples, 16000, on_level=tts_levels.append)

    assert any(val > 0.1 for val in tts_levels)
    assert tts_levels[-1] == 0.0
