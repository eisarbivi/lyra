"""Antigravity-style live thinking & action UI components for Lyra CLI."""

from __future__ import annotations

import json
import time
from typing import Any

from rich.console import Console
from rich.live import Live
from rich.text import Text

BRAILLE_FRAMES: tuple[str, ...] = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

COLOR_CIRCLE = "#C9D1D9"
COLOR_SUCCESS = "#4ADE80"
COLOR_FAILURE = "#E05252"
COLOR_SWITCH = "#7C5CFF"
COLOR_VERB = "bold #C4C23B"
COLOR_TEXT = "#D8DEE9"
COLOR_MUTED = "#848B98"
COLOR_SUBLINE = "#7A8290"
COLOR_SHIMMER_WAVE: tuple[str, ...] = ("#7C5CFF", "#6355F5", "#5B5AF7", "#6D6F96")

_META_STEPS = {"", "user_input", "agent_response", "planner_response", "thinking", "thought"}


def truncate_preview(text: str, max_len: int = 60) -> str:
    """Collapse newlines/whitespace into a single line and truncate cleanly."""
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_len:
        return collapsed
    if max_len <= 3:
        return collapsed[:max_len]
    return collapsed[: max_len - 3].rstrip() + "..."


def render_shimmer_text(label: str, frame: int) -> Text:
    """Render a label with a smooth sweeping indigo/purple shimmer highlight."""
    rendered = Text()
    if not label:
        return rendered

    cycle = len(label) + 8
    center = (frame % cycle) - 2
    for idx, ch in enumerate(label):
        dist = abs(idx - center)
        if dist < len(COLOR_SHIMMER_WAVE):
            style = COLOR_SHIMMER_WAVE[dist]
        else:
            style = COLOR_MUTED
        rendered.append(ch, style=style)
    return rendered


def format_thought_line(elapsed_s: float, preview: str = "") -> Text:
    """Format a completed thought summary line (`○ Thought for Xs (...)`)."""
    line = Text()
    line.append("○ ", style=COLOR_CIRCLE)
    line.append(f"Thought for {elapsed_s:.1f}s", style=COLOR_TEXT)
    cleaned_preview = truncate_preview(preview, max_len=64) if preview else ""
    if cleaned_preview:
        line.append(f" ({cleaned_preview})", style=COLOR_TEXT)
    return line


def format_action_line(
    verb: str,
    detail: str = "",
    ok: bool = True,
    accent: str | None = None,
    failed_suffix: bool = False,
) -> Text:
    """Format a completed tool/action line (`● Verb (detail)`)."""
    dot_color = accent if accent else (COLOR_SUCCESS if ok else COLOR_FAILURE)
    line = Text()
    line.append("● ", style=dot_color)
    line.append(verb, style=COLOR_VERB)
    cleaned_detail = truncate_preview(detail, max_len=64) if detail else ""
    if cleaned_detail:
        line.append(f" ({cleaned_detail})", style=COLOR_TEXT)
    if not ok and failed_suffix:
        line.append(" failed", style=COLOR_TEXT)
    return line


def format_live_block(label: str, frame: int, subline: str = "") -> Text:
    """Format the transient bottom spinner + optional `└ ...` subline."""
    spinner = BRAILLE_FRAMES[frame % len(BRAILLE_FRAMES)]
    block = Text()
    block.append(f"{spinner} ", style=COLOR_CIRCLE)
    block.append(" ")
    block.append_text(render_shimmer_text(label, frame))
    cleaned_subline = truncate_preview(subline, max_len=74) if subline else ""
    if cleaned_subline:
        block.append("\n└ ", style=COLOR_SUBLINE)
        block.append(cleaned_subline, style=COLOR_SUBLINE)
    return block


def humanize_agy_step(step_type: str) -> tuple[str, str]:
    """Map an Antigravity CLI step type to `(active_shimmer_label, completed_verb)`."""
    norm = step_type.strip().lower()
    if norm in {"run_command", "command", "shell", "bash", "execute_command", "command_status"}:
        return "Running command...", "Ran"
    if norm in {"view_file", "read_file", "read_browser_page", "read_resource"}:
        return "Reading file...", "Explored"
    if norm in {"list_dir", "find_by_name", "grep_search", "find_files"}:
        return "Exploring files...", "Explored"
    if norm in {
        "edit_file",
        "replace_file_content",
        "multi_replace_file_content",
        "write_file",
        "write_to_file",
    }:
        return "Editing file...", "Edited"
    if norm in {"search_web", "read_url_content"}:
        return "Searching web...", "Searched"
    if norm.startswith("browser_"):
        return "Using browser...", "Browsed"
    if norm in {"planner_response", "thinking", "thought", "agent_response"}:
        return "Thinking...", "Thought"
    if norm == "open_app":
        return "Opening app...", "Opened"
    if norm == "safari_control":
        return "Controlling Safari...", "Safari"
    if norm == "whatsapp_send":
        return "Messaging on WhatsApp...", "Messaged WhatsApp"
    if norm == "desktop_control":
        return "Adjusting desktop...", "Desktop"
    if norm == "remember_fact":
        return "Saving memory...", "Remembered"
    pretty = norm.replace("_", " ").capitalize() if norm else "Ran"
    return "Working...", pretty


class _DynamicLiveRenderable:
    def __init__(self, display: ThinkingDisplay) -> None:
        self._display = display

    def __rich__(self) -> Text:
        return self._display._render_live()


class ThinkingDisplay:
    """Transient Antigravity-style bottom live status + permanent step/thought log."""

    def __init__(
        self,
        console: Console,
        label: str = "Thinking...",
        subline: str = "",
        refresh_per_second: int = 14,
    ) -> None:
        self.console = console
        self._label = label
        self._subline = subline
        self._refresh_per_second = refresh_per_second
        self._start_time = time.monotonic()
        self._thought_start = self._start_time
        self._thought_buf = ""
        self._live: Live | None = None
        self._started = False
        self._paused = False

    def _render_live(self) -> Text:
        frame = int((time.monotonic() - self._start_time) * self._refresh_per_second)
        return format_live_block(self._label, frame, self._subline)

    def _print_permanent(self, renderable: Any) -> None:
        if self._live is not None and self._started and not self._paused:
            self._live.console.print(renderable)
        else:
            self.console.print(renderable)

    def _refresh_live(self) -> None:
        if self._live is not None and self._started and not self._paused:
            self._live.refresh()

    def start(self) -> ThinkingDisplay:
        if not self._started:
            self._start_time = time.monotonic()
            self._thought_start = self._start_time
            self._live = Live(
                _DynamicLiveRenderable(self),
                console=self.console,
                refresh_per_second=self._refresh_per_second,
                transient=True,
            )
            self._live.start()
            self._started = True
            self._paused = False
        return self

    def stop(self) -> None:
        if self._live is not None and self._started:
            if not self._paused:
                self._live.stop()
            self._live = None
            self._started = False
            self._paused = False

    def pause(self) -> None:
        if self._live is not None and self._started and not self._paused:
            self._live.stop()
            self._paused = True

    def resume(self) -> None:
        if self._live is not None and self._started and self._paused:
            self._live.start()
            self._paused = False

    def __enter__(self) -> ThinkingDisplay:
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        del exc_type, exc, tb
        self.stop()

    def set_status(self, label: str, subline: str | None = None) -> None:
        self._label = label
        if subline is not None:
            self._subline = subline
        self._refresh_live()

    def append_thinking(self, chunk: str) -> None:
        if not chunk:
            return
        if not self._thought_buf:
            self._thought_start = time.monotonic()
        self._thought_buf += chunk
        self._subline = truncate_preview(self._thought_buf, max_len=74)
        self._refresh_live()

    def commit_thought(
        self,
        elapsed_s: float | None = None,
        preview: str | None = None,
    ) -> None:
        dur = (
            float(elapsed_s)
            if elapsed_s is not None
            else max(0.0, time.monotonic() - self._thought_start)
        )
        raw_preview = preview if preview is not None else self._thought_buf
        cleaned = raw_preview.strip() if raw_preview else ""
        self._print_permanent(format_thought_line(dur, cleaned))
        self._thought_buf = ""
        self._thought_start = time.monotonic()
        self._subline = ""
        self._refresh_live()

    def commit_action(
        self,
        verb: str,
        detail: str = "",
        ok: bool = True,
        accent: str | None = None,
        failed_suffix: bool = False,
    ) -> None:
        self._print_permanent(
            format_action_line(
                verb,
                detail=detail,
                ok=ok,
                accent=accent,
                failed_suffix=failed_suffix,
            )
        )

    def handle_agy_event(self, kind: str, payload: str) -> None:
        """Render streamed Antigravity CLI events in the Antigravity CLI aesthetic."""
        if kind == "switch":
            self.commit_action(
                "Using Antigravity CLI...",
                detail=payload,
                ok=True,
                accent=COLOR_SWITCH,
            )
            self.set_status("Using Antigravity CLI...", subline=payload)
            return

        if kind == "thinking":
            self._label = "Thinking..."
            self.append_thinking(payload)
            return

        if kind == "thought_done":
            data = _safe_json(payload)
            dur = float(data.get("duration_s", 0.0) or 0.0)
            thought = str(data.get("thought") or "").strip() or self._thought_buf.strip()
            t_tok = int(data.get("thinking_tokens", 0) or 0)
            if not thought and t_tok > 0:
                thought = f"{t_tok} thinking tokens"
            self.commit_thought(elapsed_s=dur, preview=thought)
            return

        if kind == "step_start":
            if self._thought_buf.strip():
                self.commit_thought()
            data = _safe_json(payload)
            step_type = str(data.get("step_type", ""))
            detail = str(data.get("detail", ""))
            if step_type.strip().lower() in _META_STEPS:
                return
            active_label, _ = humanize_agy_step(step_type)
            self.set_status(active_label, subline=detail)
            return

        if kind == "step_done":
            if self._thought_buf.strip():
                self.commit_thought()
            data = _safe_json(payload)
            step_type = str(data.get("step_type", ""))
            detail = str(data.get("detail", ""))
            ok = bool(data.get("ok", True))
            err = str(data.get("error", "") or "").strip()
            _, verb = humanize_agy_step(step_type)
            final_detail = detail or err
            self.commit_action(
                verb,
                detail=final_detail,
                ok=ok,
                failed_suffix=not ok,
            )
            self.set_status("Using Antigravity CLI...", subline="")
            return

        if kind == "done":
            if self._thought_buf.strip():
                self.commit_thought()
            self.set_status("Thinking...", subline="")
            return


def _safe_json(payload: str) -> dict[str, Any]:
    if not payload:
        return {}
    try:
        parsed = json.loads(payload)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    return {}
