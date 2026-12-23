"""Local HTTP + SSE backend for the Lyra Desktop App."""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import secrets
import signal
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlparse
import uuid

from lyra import __version__
from lyra.agent import LyraAgent
from lyra.config import LyraConfig
from lyra.language import detect_language
from lyra.overlay import OverlayBridge, play_chime
from lyra.permissions import (
    classify_permission_reply,
    detect_session_permission_change,
    format_natural_permission_prompt,
)
from lyra.stt import VoiceRecorder, WhisperSTT
from lyra.tools import ToolExecutor
from lyra.tts import NeuralTTS, VALID_VOICE_STYLES
from lyra.ui import humanize_agy_step, truncate_preview

DESKTOP_UI_DIR = Path(__file__).resolve().parent / "desktop_ui"


def _speak_with_level(
    tts: NeuralTTS,
    text: str,
    lang: str,
    stop_check: Any = None,
    on_level: Any = None,
) -> bool:
    """Call `tts.speak` while staying compatible with stub/mock TTS in tests."""
    kwargs: dict[str, Any] = {"lang": lang}
    if stop_check is not None:
        kwargs["stop_check"] = stop_check
    if on_level is not None:
        try:
            return bool(tts.speak(text, on_level=on_level, **kwargs))
        except TypeError:
            pass
    return bool(tts.speak(text, **kwargs))


class DesktopSession:
    """Thread-safe controller bridging LyraAgent/voice/agy with the desktop UI over SSE."""

    def __init__(
        self,
        config: LyraConfig | None = None,
        overlay_enabled: bool = True,
        agent: LyraAgent | None = None,
        executor: ToolExecutor | None = None,
        tts: NeuralTTS | None = None,
        recorder: VoiceRecorder | None = None,
        stt: WhisperSTT | None = None,
        overlay: OverlayBridge | None = None,
    ) -> None:
        self.config = config or LyraConfig()
        self.state = "idle"
        self.status_label = ""
        self.status_subline = ""
        self.live_active = False
        self.last_lang = self.config.language if self.config.language in ("en", "id") else "en"
        self.messages: list[dict[str, Any]] = []

        self._state_lock = threading.Lock()
        self._turn_lock = threading.Lock()
        self._interrupt_event = threading.Event()
        self._live_stop_event = threading.Event()
        self._live_thread: threading.Thread | None = None
        self._subscribers: set[queue.Queue[tuple[str, dict[str, Any]]]] = set()
        self._pending_permissions: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._last_level_ts = 0.0
        self._active_trace: list[dict[str, Any]] = []
        self._agy_thought_buf = ""

        self.overlay = overlay or OverlayBridge(enabled=overlay_enabled)
        if overlay is None and overlay_enabled:
            self.overlay.start()

        self.tts = tts or NeuralTTS(
            voices_dir=self.config.voices_dir,
            style=self.config.voice_style,
            enabled=not self.config.mute,
            rate=self.config.speech_rate,
        )
        self.recorder = recorder or VoiceRecorder()
        self.stt = stt or WhisperSTT(model_name=self.config.whisper_model)

        self.executor = executor or ToolExecutor(
            memory_file=self.config.memory_file,
            confirm_fn=self._confirm_tool,
            confirm_all=self.config.confirm_all,
            on_control_state=self._on_control_state,
            on_agy_event=self._on_agy_event,
            agy_model=self.config.agy_model,
        )
        self.agent = agent or LyraAgent(config=self.config, executor=self.executor)

    def subscribe(self) -> queue.Queue[tuple[str, dict[str, Any]]]:
        q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=256)
        with self._state_lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self._state_lock:
            self._subscribers.discard(q)

    def broadcast(self, event: str, data: dict[str, Any]) -> None:
        with self._state_lock:
            targets = list(self._subscribers)
        for q in targets:
            try:
                q.put_nowait((event, data))
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait((event, data))
                except queue.Empty:
                    pass

    def _set_state(
        self,
        state: str,
        label: str = "",
        subline: str = "",
    ) -> None:
        with self._state_lock:
            self.state = state
            self.status_label = label
            self.status_subline = subline
        self.broadcast("state", {"state": state, "label": label, "subline": subline})

    def _emit_level(self, level: float, force: bool = False) -> None:
        now = time.monotonic()
        if not force and (now - self._last_level_ts) < 0.045:
            return
        self._last_level_ts = now
        self.broadcast("level", {"value": round(max(0.0, min(1.0, level)), 3)})

    def _on_control_state(self, active: bool) -> None:
        self.overlay.set_mode("control" if active else "off")

    def _append_trace(self, item: dict[str, Any]) -> None:
        self._active_trace.append(item)
        self.broadcast("trace", item)

    def _on_agy_event(self, kind: str, payload: str) -> None:
        if kind == "switch":
            self._set_state("agy", "Using Antigravity CLI...", payload)
            self._append_trace(
                {
                    "kind": "action",
                    "verb": "Using Antigravity CLI...",
                    "detail": payload,
                    "ok": True,
                    "accent": "purple",
                }
            )
            return

        if kind == "thinking":
            self._agy_thought_buf += payload
            preview = truncate_preview(self._agy_thought_buf, max_len=78)
            self._set_state("agy", "Thinking...", preview)
            self.broadcast("thinking_delta", {"source": "agy", "chunk": payload, "preview": preview})
            return

        if kind == "thought_done":
            data = _safe_json(payload)
            dur = float(data.get("duration_s", 0.0) or 0.0)
            thought = str(data.get("thought") or "").strip() or self._agy_thought_buf.strip()
            t_tok = int(data.get("thinking_tokens", 0) or 0)
            if not thought and t_tok > 0:
                thought = f"{t_tok} thinking tokens"
            self._agy_thought_buf = ""
            self._append_trace(
                {
                    "kind": "thought",
                    "elapsed_s": round(dur, 1),
                    "preview": truncate_preview(thought, max_len=74),
                    "full": thought,
                }
            )
            return

        if kind == "step_start":
            if self._agy_thought_buf.strip():
                self._append_trace(
                    {
                        "kind": "thought",
                        "elapsed_s": 0.0,
                        "preview": truncate_preview(self._agy_thought_buf, max_len=74),
                        "full": self._agy_thought_buf.strip(),
                    }
                )
                self._agy_thought_buf = ""
            data = _safe_json(payload)
            step_type = str(data.get("step_type", ""))
            detail = str(data.get("detail", ""))
            active_label, _ = humanize_agy_step(step_type)
            self._set_state("agy", active_label, detail)
            return

        if kind == "step_done":
            data = _safe_json(payload)
            step_type = str(data.get("step_type", ""))
            detail = str(data.get("detail", ""))
            ok = bool(data.get("ok", True))
            err = str(data.get("error", "") or "").strip()
            _, verb = humanize_agy_step(step_type)
            self._append_trace(
                {
                    "kind": "action",
                    "verb": verb,
                    "detail": detail or err,
                    "ok": ok,
                    "failed_suffix": not ok,
                }
            )
            self._set_state("agy", "Using Antigravity CLI...", "")
            return

        if kind == "done":
            if self._agy_thought_buf.strip():
                self._append_trace(
                    {
                        "kind": "thought",
                        "elapsed_s": 0.0,
                        "preview": truncate_preview(self._agy_thought_buf, max_len=74),
                        "full": self._agy_thought_buf.strip(),
                    }
                )
                self._agy_thought_buf = ""
            self._set_state("thinking", "Thinking...", "")

    def _confirm_tool(self, tool_name: str, args: dict[str, Any]) -> bool:
        lang = self.last_lang
        question, detail = format_natural_permission_prompt(tool_name, args, lang=lang)
        req_id = uuid.uuid4().hex[:10]
        event = threading.Event()
        holder: dict[str, Any] = {"decision": "deny"}

        with self._state_lock:
            self._pending_permissions[req_id] = (event, holder)

        self._set_state("permission", "Awaiting approval", question)
        self.broadcast(
            "permission_request",
            {
                "request_id": req_id,
                "tool_name": tool_name,
                "question": question,
                "detail": detail,
            },
        )

        if self.tts.enabled:
            _speak_with_level(
                self.tts,
                question,
                lang=lang,
                stop_check=lambda: event.is_set() or self._interrupt_event.is_set(),
                on_level=self._emit_level,
            )

        voice_stop = threading.Event()

        def _voice_listener() -> None:
            if not self.live_active or event.is_set():
                return
            play_chime("Tink")
            try:
                audio = self.recorder.record_until_silence(
                    start_timeout=12.0,
                    stop_check=lambda: event.is_set() or voice_stop.is_set() or self._interrupt_event.is_set(),
                    on_level=self._emit_level,
                )
            except Exception:
                return
            if event.is_set() or audio.size == 0:
                return
            try:
                spoken_reply, _ = self.stt.transcribe(audio, language=self.config.language)
            except Exception:
                return
            if spoken_reply and not event.is_set():
                intent = classify_permission_reply(spoken_reply)
                self.resolve_permission(req_id, intent)

        if self.live_active and not self.config.text_only:
            threading.Thread(target=_voice_listener, daemon=True).start()

        event.wait(timeout=120.0)
        voice_stop.set()

        with self._state_lock:
            self._pending_permissions.pop(req_id, None)

        decision = str(holder.get("decision", "deny"))
        self.broadcast("permission_resolved", {"request_id": req_id, "decision": decision})

        if decision == "allow_session":
            self.executor.auto_approve_session = True
            self._append_trace(
                {
                    "kind": "action",
                    "verb": "Permissions",
                    "detail": "auto-approve enabled for this session",
                    "ok": True,
                }
            )
            self.broadcast("settings", self.snapshot_settings())
            return True
        return decision == "allow_once"

    def resolve_permission(self, request_id: str, decision: str) -> bool:
        """Resolve a pending confirmation prompt from UI button or voice reply."""
        norm = decision if decision in ("allow_once", "allow_session", "deny") else "deny"
        with self._state_lock:
            entry = self._pending_permissions.get(request_id)
        if entry is None:
            return False
        event, holder = entry
        holder["decision"] = norm
        event.set()
        return True

    def snapshot_settings(self) -> dict[str, Any]:
        return {
            "version": __version__,
            "model": self.config.model,
            "agy_model": self.config.agy_model,
            "think": self.config.think,
            "mute": not self.tts.enabled,
            "voice_style": self.tts.style,
            "voice_styles": list(VALID_VOICE_STYLES),
            "language": self.config.language,
            "auto_approve": self.executor.auto_approve_session,
            "live_active": self.live_active,
        }

    def snapshot_state(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "state": self.state,
                "label": self.status_label,
                "subline": self.status_subline,
                "settings": self.snapshot_settings(),
                "messages": list(self.messages),
            }

    def submit_text(self, text: str) -> dict[str, Any]:
        cleaned = text.strip()
        if not cleaned:
            return {"ok": False, "error": "Empty message"}

        if cleaned.startswith("/"):
            if cleaned.lower().startswith("/agy "):
                task = cleaned[5:].strip()
                if not task:
                    return {"ok": False, "error": "Usage: /agy <task>"}
                threading.Thread(target=self._run_direct_agy, args=(task,), daemon=True).start()
                return {"ok": True, "queued": True}
            return self._handle_slash(cleaned)

        threading.Thread(
            target=self._run_chat_turn,
            args=(cleaned, None),
            daemon=True,
        ).start()
        return {"ok": True, "queued": True}

    def _handle_slash(self, raw: str) -> dict[str, Any]:
        parts = raw.strip().split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip().lower() if len(parts) > 1 else ""
        raw_arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "/clear":
            self.clear_history()
            return {"ok": True, "action": "cleared"}
        if cmd == "/think":
            self.update_settings({"think": not self.config.think})
            return {"ok": True}
        if cmd == "/mute":
            self.update_settings({"mute": True})
            return {"ok": True}
        if cmd == "/unmute":
            self.update_settings({"mute": False})
            return {"ok": True}
        if cmd == "/voice-style" and arg in VALID_VOICE_STYLES:
            self.update_settings({"voice_style": arg})
            return {"ok": True}
        if cmd == "/lang" and arg in ("auto", "en", "id"):
            self.update_settings({"language": arg})
            return {"ok": True}
        if cmd == "/model" and raw_arg:
            self.update_settings({"model": raw_arg})
            return {"ok": True}
        if cmd == "/permissions":
            if arg in ("auto", "on", "yes"):
                self.update_settings({"auto_approve": True})
            elif arg in ("ask", "off", "no"):
                self.update_settings({"auto_approve": False})
            return {"ok": True}
        if cmd == "/glow":
            self.overlay.set_mode("control")
            threading.Timer(1.6, lambda: self.overlay.set_mode("off")).start()
            return {"ok": True}
        return {"ok": False, "error": f"Unknown command: {cmd}"}

    def _run_direct_agy(self, task: str) -> None:
        with self._turn_lock:
            self._interrupt_event.clear()
            self._active_trace = []
            self._agy_thought_buf = ""

            user_msg = {"id": uuid.uuid4().hex[:8], "role": "user", "content": f"/agy {task}"}
            self.messages.append(user_msg)
            self.broadcast("user_message", user_msg)
            self._set_state("agy", "Using Antigravity CLI...", task[:72])

            result = self.executor.execute("delegate_to_antigravity", {"task": task})
            lang = detect_language(result, fallback="en")
            reply_msg = {
                "id": uuid.uuid4().hex[:8],
                "role": "assistant",
                "content": result,
                "lang": lang,
                "trace": list(self._active_trace),
            }
            self.messages.append(reply_msg)
            self.broadcast("assistant_message", reply_msg)

            if self.tts.enabled and not self._interrupt_event.is_set():
                self._set_state("speaking", "Speaking...", "")
                _speak_with_level(
                    self.tts,
                    result,
                    lang=lang,
                    stop_check=self._interrupt_event.is_set,
                    on_level=self._emit_level,
                )
            self._emit_level(0.0, force=True)
            self._set_state("idle" if not self.live_active else "listening")

    def _run_chat_turn(self, user_text: str, input_lang: str | None) -> bool:
        with self._turn_lock:
            self._interrupt_event.clear()
            self._active_trace = []
            self._agy_thought_buf = ""

            if self.config.language in ("en", "id"):
                self.last_lang = self.config.language
            else:
                self.last_lang = detect_language(user_text, fallback=input_lang or self.last_lang)

            perm_change = detect_session_permission_change(user_text)
            if perm_change is not None:
                self.executor.auto_approve_session = perm_change
                self.broadcast("settings", self.snapshot_settings())

            user_msg = {"id": uuid.uuid4().hex[:8], "role": "user", "content": user_text}
            self.messages.append(user_msg)
            self.broadcast("user_message", user_msg)

            live_thought_buf = ""
            last_think_emit = 0.0

            def _on_thinking(chunk: str) -> None:
                nonlocal live_thought_buf, last_think_emit
                live_thought_buf += chunk
                now = time.monotonic()
                if (now - last_think_emit) < 0.10:
                    return
                last_think_emit = now
                preview = truncate_preview(live_thought_buf, max_len=78)
                self._set_state("thinking", "Thinking...", preview)
                self.broadcast(
                    "thinking_delta",
                    {"source": "lyra", "chunk": chunk, "preview": preview},
                )

            def _on_step_thought(dur: float, thought: str) -> None:
                self._append_trace(
                    {
                        "kind": "thought",
                        "elapsed_s": round(dur, 1),
                        "preview": truncate_preview(thought, max_len=74),
                        "full": thought.strip(),
                    }
                )

            def _on_tool(name: str, tool_args: dict[str, Any], result: str) -> None:
                ok = not result.startswith(("Error:", "Cancelled:"))
                verb_map = {
                    "open_app": ("Opened", str(tool_args.get("app_name", ""))),
                    "search_web": ("Searched", str(tool_args.get("query", ""))),
                    "safari_control": (
                        "Safari",
                        str(tool_args.get("query") or tool_args.get("action", "read_active")),
                    ),
                    "whatsapp_send": ("Messaged WhatsApp", str(tool_args.get("recipient", ""))),
                    "desktop_control": (
                        "Desktop",
                        f"{tool_args.get('action', '')} {tool_args.get('value', '')}".strip(),
                    ),
                    "read_file": ("Explored", str(tool_args.get("path", ""))),
                    "write_file": ("Edited", str(tool_args.get("path", ""))),
                    "remember_fact": ("Remembered", str(tool_args.get("fact", ""))),
                }
                if name in verb_map:
                    verb, detail = verb_map[name]
                    self._append_trace(
                        {
                            "kind": "action",
                            "verb": verb,
                            "detail": detail,
                            "ok": ok,
                            "failed_suffix": not ok,
                        }
                    )
                    if name in ("open_app", "search_web") and ok:
                        self.broadcast("companion_dock", {"reason": name, "target": detail})
                    elif name == "whatsapp_send" and ok:
                        self.broadcast("companion_dock", {"reason": name, "target": "WhatsApp"})
                    elif name == "safari_control" and ok and tool_args.get("action") in ("open_tabs", "switch_tab"):
                        self.broadcast("companion_dock", {"reason": name, "target": "Safari"})
                elif name == "delegate_to_antigravity" and not ok:
                    self._append_trace(
                        {
                            "kind": "action",
                            "verb": "Using Antigravity CLI...",
                            "detail": result.splitlines()[0][:64] if result else "failed",
                            "ok": False,
                            "failed_suffix": True,
                        }
                    )
                self._set_state("thinking", "Thinking...", "")

            self._set_state("thinking", "Thinking...", "")
            reply, reply_lang = self.agent.chat(
                user_text,
                input_lang=input_lang,
                on_tool_event=_on_tool,
                on_thinking=_on_thinking,
                on_step_thought=_on_step_thought,
            )

            step_elapsed = float(
                self.agent.last_stats.get("step_elapsed_s")
                or self.agent.last_stats.get("elapsed_s", 0.0)
            )
            thought_text = str(self.agent.last_stats.get("thought") or "")
            self._append_trace(
                {
                    "kind": "thought",
                    "elapsed_s": round(step_elapsed, 1),
                    "preview": truncate_preview(thought_text, max_len=74),
                    "full": thought_text.strip(),
                }
            )

            reply_msg = {
                "id": uuid.uuid4().hex[:8],
                "role": "assistant",
                "content": reply,
                "lang": reply_lang,
                "trace": list(self._active_trace),
            }
            self.messages.append(reply_msg)
            self.broadcast("assistant_message", reply_msg)

            interrupted = False
            if self.tts.enabled and not self._interrupt_event.is_set():
                self._set_state("speaking", "Speaking...", "")
                interrupted = _speak_with_level(
                    self.tts,
                    reply,
                    lang=reply_lang,
                    stop_check=self._interrupt_event.is_set,
                    on_level=self._emit_level,
                )

            self._emit_level(0.0, force=True)
            self._set_state("idle")
            return bool(interrupted)

    def toggle_live(self) -> dict[str, Any]:
        if self.live_active:
            self._live_stop_event.set()
            self.live_active = False
            self.overlay.set_mode("off")
            self.broadcast("settings", self.snapshot_settings())
            return {"live_active": False}

        self._live_stop_event.clear()
        self.live_active = True
        self.broadcast("settings", self.snapshot_settings())
        self._live_thread = threading.Thread(target=self._run_live_loop, daemon=True)
        self._live_thread.start()
        return {"live_active": True}

    def _run_live_loop(self) -> None:
        first = True
        try:
            while not self._live_stop_event.is_set():
                if first:
                    play_chime("Pop")
                    first = False

                self.overlay.set_mode("listen")
                self._set_state("listening", "Listening...", "Speak naturally")
                try:
                    audio = self.recorder.record_until_silence(
                        start_timeout=15.0,
                        stop_check=self._live_stop_event.is_set,
                        on_level=self._emit_level,
                    )
                except Exception as exc:
                    self._set_state("error", "Microphone error", str(exc))
                    break
                finally:
                    self.overlay.set_mode("off")
                    self._emit_level(0.0, force=True)

                if self._live_stop_event.is_set():
                    break
                if audio.size == 0:
                    continue

                self._set_state("thinking", "Transcribing...", "")
                try:
                    spoken_text, detected_lang = self.stt.transcribe(
                        audio, language=self.config.language
                    )
                except Exception as exc:
                    self._set_state("error", "Transcription error", str(exc))
                    continue

                if self._live_stop_event.is_set():
                    break
                if not spoken_text:
                    continue

                interrupted = self._run_chat_turn(spoken_text, detected_lang)
                if interrupted or self._live_stop_event.is_set():
                    break

                for _ in range(6):
                    if self._live_stop_event.is_set():
                        return
                    time.sleep(0.05)
        finally:
            self.live_active = False
            self._live_stop_event.set()
            self.overlay.set_mode("off")
            self._emit_level(0.0, force=True)
            self._set_state("idle")
            self.broadcast("settings", self.snapshot_settings())

    def interrupt(self) -> dict[str, Any]:
        self._interrupt_event.set()
        self._live_stop_event.set()
        self.live_active = False
        with self._state_lock:
            pending = list(self._pending_permissions.items())
        for req_id, _ in pending:
            self.resolve_permission(req_id, "deny")
        self.overlay.set_mode("off")
        self._emit_level(0.0, force=True)
        self._set_state("idle")
        self.broadcast("settings", self.snapshot_settings())
        return {"ok": True}

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        if "think" in patch:
            self.config.think = bool(patch["think"])
        if "mute" in patch:
            muted = bool(patch["mute"])
            self.config.mute = muted
            self.tts.enabled = not muted
        if "voice_style" in patch:
            style = str(patch["voice_style"]).strip().lower()
            if style in VALID_VOICE_STYLES:
                self.config.voice_style = style
                self.tts.style = style
        if "language" in patch:
            lang = str(patch["language"]).strip().lower()
            if lang in ("auto", "en", "id"):
                self.config.language = lang
        if "model" in patch and str(patch["model"]).strip():
            self.config.model = str(patch["model"]).strip()
        if "auto_approve" in patch:
            self.executor.auto_approve_session = bool(patch["auto_approve"])

        snap = self.snapshot_settings()
        self.broadcast("settings", snap)
        return snap

    def clear_history(self) -> dict[str, Any]:
        self.agent.reset()
        self.messages.clear()
        self.broadcast("cleared", {})
        return {"ok": True}

    def shutdown(self) -> None:
        self.interrupt()
        self.overlay.stop()


class DesktopHTTPServer(ThreadingHTTPServer):
    """Localhost-only HTTP/SSE server guarded by a per-launch secret token."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, session: DesktopSession, port: int = 0, token: str | None = None) -> None:
        self.session = session
        self.token = token or secrets.token_urlsafe(24)
        super().__init__(("127.0.0.1", port), _make_handler(self))


def _make_handler(server_ref: DesktopHTTPServer) -> type[BaseHTTPRequestHandler]:
    class _Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            del format, args

        def _authorized(self, parsed_query: dict[str, list[str]]) -> bool:
            header_token = self.headers.get("X-Lyra-Token", "")
            query_token = (parsed_query.get("token") or [""])[0]
            return secrets.compare_digest(header_token, server_ref.token) or secrets.compare_digest(
                query_token, server_ref.token
            )

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(min(length, 1_000_000))
            try:
                parsed = json.loads(raw.decode("utf-8"))
                return parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                return {}

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            path = parsed.path

            if path == "/assets/styles.css":
                css_file = DESKTOP_UI_DIR / "styles.css"
                self._send_bytes(HTTPStatus.OK, "text/css; charset=utf-8", css_file.read_bytes())
                return

            if path == "/assets/app.js":
                js_file = DESKTOP_UI_DIR / "app.js"
                self._send_bytes(
                    HTTPStatus.OK, "application/javascript; charset=utf-8", js_file.read_bytes()
                )
                return

            if not self._authorized(query):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return

            if path == "/":
                html_text = (DESKTOP_UI_DIR / "index.html").read_text(encoding="utf-8")
                injected = html_text.replace("__LYRA_TOKEN__", server_ref.token)
                self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", injected.encode("utf-8"))
                return

            if path == "/api/state":
                self._send_json(HTTPStatus.OK, server_ref.session.snapshot_state())
                return

            if path == "/api/events":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()

                sub_q = server_ref.session.subscribe()
                try:
                    snap = json.dumps(server_ref.session.snapshot_state())
                    self.wfile.write(f"event: snapshot\ndata: {snap}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    while True:
                        try:
                            ev_name, ev_data = sub_q.get(timeout=15.0)
                            payload = json.dumps(ev_data)
                            self.wfile.write(
                                f"event: {ev_name}\ndata: {payload}\n\n".encode("utf-8")
                            )
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    server_ref.session.unsubscribe(sub_q)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            if not self._authorized(query):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
                return

            body = self._read_json_body()
            path = parsed.path

            if path == "/api/chat":
                res = server_ref.session.submit_text(str(body.get("text", "")))
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/live/toggle":
                self._send_json(HTTPStatus.OK, server_ref.session.toggle_live())
                return
            if path == "/api/interrupt":
                self._send_json(HTTPStatus.OK, server_ref.session.interrupt())
                return
            if path == "/api/permission":
                ok = server_ref.session.resolve_permission(
                    str(body.get("request_id", "")),
                    str(body.get("decision", "deny")),
                )
                self._send_json(HTTPStatus.OK, {"ok": ok})
                return
            if path == "/api/settings":
                self._send_json(HTTPStatus.OK, server_ref.session.update_settings(body))
                return
            if path == "/api/clear":
                self._send_json(HTTPStatus.OK, server_ref.session.clear_history())
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    return _Handler


def _safe_json(payload: str) -> dict[str, Any]:
    if not payload:
        return {}
    try:
        parsed = json.loads(payload)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lyra Desktop HTTP/SSE backend server")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--model", default=None)
    parser.add_argument("--mute", action="store_true")
    parser.add_argument("--no-overlay", action="store_true")
    args = parser.parse_args(argv)

    cfg = LyraConfig(mute=args.mute)
    if args.model:
        cfg.model = args.model

    session = DesktopSession(config=cfg, overlay_enabled=not args.no_overlay)
    server = DesktopHTTPServer(session=session, port=args.port)
    port = server.server_address[1]

    def _stop(signum: int, frame: Any) -> None:
        del signum, frame
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    sys.stdout.write(f"LYRA_READY {port} {server.token}\n")
    sys.stdout.flush()

    try:
        server.serve_forever()
    finally:
        session.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
