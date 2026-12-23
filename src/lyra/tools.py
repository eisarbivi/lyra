"""Lean Lyra tools: background Antigravity CLI delegation and personal memory."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Callable
import urllib.parse

from lyra import macos_tools

CONFIRM_REQUIRED_TOOLS = {"write_file", "whatsapp_send", "delegate_to_antigravity"}
_CONTROL_GLOW_TOOLS = {"delegate_to_antigravity"}
DEFAULT_AGY_MODEL = "gemini-4-hydrogen-medium"
_META_AGY_STEPS = {"", "user_input", "agent_response", "planner_response", "thinking", "thought"}

_APP_ALIASES: dict[str, str] = {
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "word": "Microsoft Word",
    "ms word": "Microsoft Word",
    "microsoft word": "Microsoft Word",
    "excel": "Microsoft Excel",
    "powerpoint": "Microsoft PowerPoint",
    "vscode": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "terminal": "Terminal",
    "finder": "Finder",
    "safari": "Safari",
    "notes": "Notes",
    "spotify": "Spotify",
}


def _extract_step_detail(step: dict[str, Any]) -> str:
    """Pull a concise command/path/query summary from an agy step_update dict."""
    candidates: list[dict[str, Any]] = [step]
    for nested_key in ("tool_call", "arguments", "args", "input", "metadata"):
        nested = step.get(nested_key)
        if isinstance(nested, dict):
            candidates.append(nested)
        elif isinstance(nested, str) and nested.strip().startswith("{"):
            try:
                parsed = json.loads(nested)
                if isinstance(parsed, dict):
                    candidates.append(parsed)
            except json.JSONDecodeError:
                pass

    for mapping in candidates:
        for key in (
            "command",
            "CommandLine",
            "path",
            "file_path",
            "Path",
            "target_file",
            "TargetFile",
            "query",
            "Query",
            "url",
            "Url",
            "summary",
            "description",
            "title",
            "tool_name",
            "name",
        ):
            val = mapping.get(key)
            if isinstance(val, str) and val.strip():
                return " ".join(val.strip().split())[:80]
    return ""

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open a macOS app (Safari, Chrome, Word, Notes, Spotify, etc).",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string"}},
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Search Google or open a URL in the default browser.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "safari_control",
            "description": "Read active Safari webpage text or open/list/switch/close Safari tabs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["read_active", "open_tabs", "list_tabs", "switch_tab", "close_tab"],
                    },
                    "urls": {"type": "array", "items": {"type": "string"}},
                    "query": {"type": "string"},
                    "tab_index": {"type": "integer"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "whatsapp_send",
            "description": "Send a WhatsApp message to a contact, group, or phone number.",
            "parameters": {
                "type": "object",
                "properties": {
                    "recipient": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["recipient", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_control",
            "description": "Control macOS active app, clipboard, volume, brightness, dark mode, media, window tiling, Apple Notes, notifications.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "frontmost_app",
                            "clipboard_read",
                            "clipboard_write",
                            "volume",
                            "brightness",
                            "dark_mode",
                            "media",
                            "window_tile",
                            "create_note",
                            "notify",
                        ],
                    },
                    "value": {"type": "string"},
                    "target": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a local text file.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write or append text to a local file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "append": {"type": "boolean"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Save a persistent note or preference.",
            "parameters": {
                "type": "object",
                "properties": {"fact": {"type": "string"}},
                "required": ["fact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delegate_to_antigravity",
            "description": "Delegate ONLY complex coding, debugging, or multi-step project tasks to Antigravity CLI.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task": {"type": "string"},
                    "working_dir": {"type": "string"},
                },
                "required": ["task"],
            },
        },
    },
]

_TOOL_BY_NAME: dict[str, dict[str, Any]] = {
    schema["function"]["name"]: schema for schema in TOOL_SCHEMAS
}

_INTENT_TOOL_RULES: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (
        re.compile(r"\b(open|launch|start|buka|bukain|jalankan)\b", re.IGNORECASE),
        ("open_app",),
    ),
    (
        re.compile(
            r"\b(search|google|cari|cariin|look\s+up|lookup|browse)\b|https?://|\b[\w-]+\.(com|org|net|io|dev|ai|id|edu|gov)\b",
            re.IGNORECASE,
        ),
        ("search_web",),
    ),
    (
        re.compile(
            r"\b(safari|tabs?|website|webpage|web\s+page|site|page|halaman|situs|artikel|article|links?|url|summarize|summary|ringkas|rangkum|tldr)\b",
            re.IGNORECASE,
        ),
        ("safari_control",),
    ),
    (
        re.compile(
            r"\b(whatsapp|wa|chat|message|text|dm|kirim|pesan|bilang\s+ke|kabari|hubungi)\b",
            re.IGNORECASE,
        ),
        ("whatsapp_send",),
    ),
    (
        re.compile(
            r"\b(volume|suara|mute|unmute|louder|quieter|kerasin|kecilin|brightness|terang|gelap|redup|"
            r"dark\s*mode|light\s*mode|mode\s+gelap|mode\s+terang|clipboard|copy|copied|paste|salin|"
            r"spotify|music|musik|lagu|song|play|pause|next|previous|prev|skip|window|jendela|"
            r"tile|snap|split|left\s+half|right\s+half|maximize|notes?|catatan|catat|notify|"
            r"notification|notifikasi|frontmost|active\s+app|app\s+apa|lagi\s+buka)\b",
            re.IGNORECASE,
        ),
        ("desktop_control",),
    ),
    (
        re.compile(
            r"\b(file|folder|read|write|save|append|edit|baca|tulis|simpan|dokumen|document)\b|"
            r"\.(txt|md|py|js|ts|json|csv|yaml|yml|docx|pdf)\b|~/|/users/",
            re.IGNORECASE,
        ),
        ("read_file", "write_file"),
    ),
    (
        re.compile(
            r"\b(remember|ingat|inget|jangan\s+lupa|catet|my\s+name|nomor|phone\s+number)\b",
            re.IGNORECASE,
        ),
        ("remember_fact",),
    ),
    (
        re.compile(
            r"\b(agy|antigravity|code|coding|program|script|debug|fix\s+.*bug|refactor|"
            r"build|create\s+app|buatkan\s+aplikasi|landing\s+page|scrape|automate|otomatis|"
            r"terminal|git|github|pytest|install|deploy|complex|kompleks|project|proyek|repo|"
            r"deep\s+research|riset\s+mendalam)\b",
            re.IGNORECASE,
        ),
        ("delegate_to_antigravity",),
    ),
)


def select_tools_for_message(user_text: str) -> list[dict[str, Any]]:
    """Return only the minimal tool schemas relevant to `user_text` to keep local LLM prefill fast."""
    cleaned = user_text.strip()
    if not cleaned:
        return []

    selected_names: list[str] = []
    seen: set[str] = set()
    for pattern, tool_names in _INTENT_TOOL_RULES:
        if pattern.search(cleaned):
            for name in tool_names:
                if name not in seen and name in _TOOL_BY_NAME:
                    seen.add(name)
                    selected_names.append(name)

    return [_TOOL_BY_NAME[name] for name in selected_names]


class ToolExecutor:
    """Executes Lyra's tools with natural confirmation gating, control glow, and agy streaming."""

    def __init__(
        self,
        memory_file: Path,
        confirm_fn: Callable[[str, dict[str, Any]], bool],
        confirm_all: bool = False,
        on_control_state: Callable[[bool], None] | None = None,
        on_agy_event: Callable[[str, str], None] | None = None,
        agy_model: str = DEFAULT_AGY_MODEL,
    ) -> None:
        self.memory_file = memory_file
        self.confirm_fn = confirm_fn
        self.confirm_all = confirm_all
        self.auto_approve_session = False
        self.on_control_state = on_control_state
        self.on_agy_event = on_agy_event
        self.agy_model = agy_model
        self._dispatch: dict[str, Callable[..., str]] = {
            "open_app": self.open_app,
            "search_web": self.search_web,
            "safari_control": self.safari_control,
            "whatsapp_send": self.whatsapp_send,
            "desktop_control": self.desktop_control,
            "read_file": self.read_file,
            "write_file": self.write_file,
            "remember_fact": self.remember_fact,
            "delegate_to_antigravity": self.delegate_to_antigravity,
        }

    def requires_confirmation(self, name: str) -> bool:
        """Return whether a tool call requires explicit user approval before running."""
        if self.auto_approve_session:
            return False
        return self.confirm_all or name in CONFIRM_REQUIRED_TOOLS

    def execute(self, name: str, arguments: dict[str, Any] | None = None) -> str:
        """Validate, optionally confirm, and run a named tool."""
        handler = self._dispatch.get(name)
        if handler is None:
            return f"Error: Unknown tool '{name}'."

        args = arguments if isinstance(arguments, dict) else {}

        if self.requires_confirmation(name):
            if not self.confirm_fn(name, args):
                return f"Cancelled: user declined to run {name}."

        glow_active = name in _CONTROL_GLOW_TOOLS and self.on_control_state is not None
        if glow_active:
            self.on_control_state(True)
        try:
            return handler(**args)
        except TypeError as exc:
            return f"Error: Invalid arguments for {name}: {exc}"
        except Exception as exc:
            return f"Error running {name}: {exc}"
        finally:
            if glow_active:
                self.on_control_state(False)

    def _emit_agy(self, kind: str, text: str) -> None:
        if self.on_agy_event is not None and text:
            self.on_agy_event(kind, text)

    def open_app(self, app_name: str) -> str:
        """Open a macOS application directly using `open -a`."""
        cleaned = app_name.strip()
        if not cleaned:
            return "Error: App name cannot be empty."
        resolved = _APP_ALIASES.get(cleaned.lower(), cleaned)
        proc = subprocess.run(
            ["open", "-a", resolved],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
            return f"Error: Could not open '{resolved}': {err}"
        return f"Opened {resolved}."

    def search_web(self, query: str) -> str:
        """Open a Google search or direct URL in the user's default browser."""
        cleaned = query.strip()
        if not cleaned:
            return "Error: Search query or URL cannot be empty."
        if cleaned.lower().startswith(("http://", "https://")):
            url = cleaned
        else:
            url = f"https://www.google.com/search?q={urllib.parse.quote_plus(cleaned)}"

        proc = subprocess.run(
            ["open", url],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
            return f"Error: Could not open browser: {err}"
        return f"Opened browser for: {cleaned}"

    def safari_control(
        self,
        action: str = "read_active",
        urls: list[str] | str | None = None,
        query: str = "",
        tab_index: int | None = None,
    ) -> str:
        """Read active Safari page text or manage Safari tabs."""
        return macos_tools.safari_control(
            action=action,
            urls=urls,
            query=query,
            tab_index=tab_index,
        )

    def whatsapp_send(self, recipient: str, message: str) -> str:
        """Send a WhatsApp message to a contact, number, or group."""
        return macos_tools.whatsapp_send(
            recipient=recipient,
            message=message,
            memory_file=self.memory_file,
        )

    def desktop_control(self, action: str, value: str = "", target: str = "") -> str:
        """Control macOS desktop features (windows, clipboard, volume, media, dark mode, notes)."""
        return macos_tools.desktop_control(action=action, value=value, target=target)

    def read_file(self, path: str) -> str:
        """Read a local text file directly."""
        cleaned = path.strip()
        if not cleaned:
            return "Error: File path cannot be empty."
        target = Path(cleaned).expanduser().resolve()
        if not target.exists():
            return f"Error: File not found: {target}"
        if target.is_dir():
            return f"Error: Path is a directory, not a file: {target}"

        text = target.read_text(encoding="utf-8", errors="replace")
        if not text:
            return "(empty file)"
        if len(text) > 8000:
            return text[:8000] + "\n... [truncated after 8000 chars]"
        return text

    def write_file(self, path: str, content: str, append: bool = False) -> str:
        """Write or append UTF-8 text to a local file directly."""
        cleaned = path.strip()
        if not cleaned:
            return "Error: File path cannot be empty."
        target = Path(cleaned).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)

        if append and target.exists():
            with target.open("a", encoding="utf-8") as fh:
                fh.write(content)
            return f"Appended to {target}"

        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} chars to {target}"

    def delegate_to_antigravity(self, task: str, working_dir: str = "") -> str:
        cleaned_task = task.strip()
        if not cleaned_task:
            return "Error: Task description for Antigravity CLI cannot be empty."

        agy_bin = shutil.which("agy") or str(Path.home() / ".local" / "bin" / "agy")
        if not Path(agy_bin).exists():
            return "Error: Antigravity CLI (`agy`) was not found on this Mac."

        cwd = Path(working_dir).expanduser().resolve() if working_dir.strip() else Path.cwd()
        if not cwd.exists() or not cwd.is_dir():
            return f"Error: Working directory not found: {cwd}"

        agy_model = self.agy_model.strip()
        cwd_label = cwd.name or str(cwd)
        switch_detail = f"{agy_model} · {cwd_label}" if agy_model else cwd_label
        self._emit_agy("switch", switch_detail)

        cmd = [
            agy_bin,
            "-p",
            cleaned_task,
            "--output-format",
            "stream-json",
            "--dangerously-skip-permissions",
            "--print-timeout",
            "300s",
        ]
        if agy_model:
            cmd.extend(["--model", agy_model])

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        final_response = ""
        error_msg = ""
        text_deltas: list[str] = []
        step_thoughts: dict[int, list[str]] = {}
        step_start_times: dict[int, float] = {}
        step_types: dict[int, str] = {}
        step_details: dict[int, str] = {}
        started_action_steps: set[int] = set()
        done_steps: set[int] = set()
        emitted_thoughts: set[int] = set()

        try:
            if proc.stdout is not None:
                for raw_line in proc.stdout:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    event = payload.get("event")
                    if event == "step_update":
                        step = payload.get("step_update") or {}
                        step_idx = int(step.get("step_index", -1))
                        state = str(step.get("state", "")).upper()
                        step_type = str(step.get("step_type", "") or step_types.get(step_idx, ""))
                        if step_type:
                            step_types[step_idx] = step_type
                        if step_idx not in step_start_times:
                            step_start_times[step_idx] = time.monotonic()

                        detail = _extract_step_detail(step) or step_details.get(step_idx, "")
                        if detail:
                            step_details[step_idx] = detail

                        think_chunk = (
                            step.get("thinking_delta")
                            or step.get("thinking")
                            or step.get("thought_delta")
                            or step.get("thought")
                            or step.get("reasoning_delta")
                            or step.get("reasoning")
                            or ""
                        )
                        if think_chunk:
                            chunk_str = str(think_chunk)
                            step_thoughts.setdefault(step_idx, []).append(chunk_str)
                            self._emit_agy("thinking", chunk_str)

                        delta = step.get("text_delta")
                        if delta:
                            text_deltas.append(str(delta))

                        is_action = step_type.strip().lower() not in _META_AGY_STEPS
                        if (
                            is_action
                            and state in ("ACTIVE", "RUNNING", "PENDING")
                            and step_idx not in started_action_steps
                        ):
                            started_action_steps.add(step_idx)
                            self._emit_agy(
                                "step_start",
                                json.dumps({"step_type": step_type, "detail": detail}),
                            )

                        if state in ("DONE", "ERROR", "FAILED", "CANCELED") and step_idx not in done_steps:
                            done_steps.add(step_idx)
                            dur = float(step.get("duration_seconds") or 0.0)
                            if dur <= 0.0:
                                dur = max(0.0, time.monotonic() - step_start_times.get(step_idx, time.monotonic()))
                            usage = step.get("usage") or {}
                            t_tok = int(usage.get("thinking_tokens", 0) or 0)
                            thought_str = "".join(step_thoughts.get(step_idx, [])).strip()

                            if (thought_str or t_tok > 0) and step_idx not in emitted_thoughts:
                                emitted_thoughts.add(step_idx)
                                self._emit_agy(
                                    "thought_done",
                                    json.dumps(
                                        {
                                            "duration_s": round(dur, 2),
                                            "thought": thought_str,
                                            "thinking_tokens": t_tok,
                                        }
                                    ),
                                )

                            if is_action:
                                step_error = str(step.get("error") or "").strip()
                                ok = (state == "DONE") and not step_error
                                self._emit_agy(
                                    "step_done",
                                    json.dumps(
                                        {
                                            "step_type": step_type,
                                            "detail": detail,
                                            "ok": ok,
                                            "error": step_error,
                                        }
                                    ),
                                )
                    elif event == "result":
                        res = payload.get("result") or {}
                        if str(res.get("status", "")).upper() == "ERROR":
                            error_msg = str(res.get("error") or res.get("response") or "")
                        else:
                            final_response = str(res.get("response") or "")

            returncode = proc.wait(timeout=310)
            stderr_text = proc.stderr.read().strip() if proc.stderr is not None else ""
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            return "Antigravity CLI timed out after 300s."
        except KeyboardInterrupt:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise
        finally:
            self._emit_agy("done", "ok")

        output = (final_response or "".join(text_deltas)).strip()
        if returncode != 0 or error_msg:
            detail = error_msg or stderr_text or output or f"exit code {returncode}"
            return f"Antigravity CLI error: {detail[:1500]}"
        if not output:
            return "Antigravity CLI finished with no text output."
        if len(output) > 6000:
            return output[:6000] + "\n... [truncated after 6000 chars]"
        return output

    def remember_fact(self, fact: str) -> str:
        cleaned = " ".join(fact.strip().splitlines()).strip()
        if not cleaned:
            return "Error: Cannot save an empty fact."

        self.memory_file.parent.mkdir(parents=True, exist_ok=True)
        existing_lines: list[str] = []
        if self.memory_file.exists():
            existing_lines = self.memory_file.read_text(encoding="utf-8").splitlines()

        for line in existing_lines:
            if line.endswith(f"] {cleaned}") or line.strip() == cleaned:
                return f"Already remembered: {cleaned}"

        stamp = datetime.now().strftime("%Y-%m-%d")
        with self.memory_file.open("a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {cleaned}\n")

        return f"Remembered: {cleaned}"
