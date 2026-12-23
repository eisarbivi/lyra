"""Tests for Antigravity-style thinking & action UI formatting and ThinkingDisplay."""

from io import StringIO
import json

from rich.console import Console

from lyra.ui import (
    COLOR_FAILURE,
    COLOR_SUCCESS,
    COLOR_SWITCH,
    ThinkingDisplay,
    format_action_line,
    format_live_block,
    format_thought_line,
    humanize_agy_step,
    render_shimmer_text,
    truncate_preview,
)


def test_truncate_preview_and_thought_line_are_markup_safe() -> None:
    text = format_thought_line(
        14.0,
        "Initial [hypothesis]:\nThe system   is underperforming significantly during heavy load",
    )
    assert text.plain.startswith("○ Thought for 14.0s (Initial [hypothesis]: The system is")
    assert text.plain.endswith("...)")
    assert truncate_preview("hello\n  world", max_len=20) == "hello world"

    bare = format_thought_line(1.5, "")
    assert bare.plain == "○ Thought for 1.5s"


def test_format_action_line_styles_success_failure_and_switch() -> None:
    ok_line = format_action_line("Ran", "2 commands", ok=True)
    assert ok_line.plain == "● Ran (2 commands)"
    assert ok_line.spans[0].style == COLOR_SUCCESS

    fail_line = format_action_line("Ran", "agy models", ok=False, failed_suffix=True)
    assert fail_line.plain == "● Ran (agy models) failed"
    assert fail_line.spans[0].style == COLOR_FAILURE

    switch_line = format_action_line(
        "Using Antigravity CLI...",
        detail="gemini-4-hydrogen-medium · lyra",
        accent=COLOR_SWITCH,
    )
    assert switch_line.plain == "● Using Antigravity CLI... (gemini-4-hydrogen-medium · lyra)"
    assert switch_line.spans[0].style == COLOR_SWITCH


def test_render_shimmer_text_and_live_block() -> None:
    t0 = render_shimmer_text("Running command...", frame=0)
    t3 = render_shimmer_text("Running command...", frame=3)
    assert t0.plain == "Running command..."
    assert [s.style for s in t0.spans] != [s.style for s in t3.spans]

    block = format_live_block("Reading file...", frame=2, subline="src/lyra/[cli].py")
    assert block.plain.splitlines()[0].endswith("Reading file...")
    assert block.plain.splitlines()[1] == "└ src/lyra/[cli].py"


def test_humanize_agy_step_mappings() -> None:
    assert humanize_agy_step("run_command") == ("Running command...", "Ran")
    assert humanize_agy_step("view_file") == ("Reading file...", "Explored")
    assert humanize_agy_step("edit_file") == ("Editing file...", "Edited")
    assert humanize_agy_step("search_web") == ("Searching web...", "Searched")


def test_thinking_display_handles_agy_event_sequence() -> None:
    buf = StringIO()
    test_console = Console(file=buf, width=120, force_terminal=False)
    with ThinkingDisplay(test_console, label="Thinking...") as display:
        display.handle_agy_event("switch", "gemini-4-hydrogen-medium · lyra")
        display.handle_agy_event("thinking", "Inspecting ")
        display.handle_agy_event("thinking", "test suite")
        display.handle_agy_event(
            "thought_done",
            json.dumps({"duration_s": 2.4, "thought": "Inspecting test suite", "thinking_tokens": 18}),
        )
        display.handle_agy_event(
            "step_start",
            json.dumps({"step_type": "run_command", "detail": "uv run pytest"}),
        )
        display.handle_agy_event(
            "step_done",
            json.dumps({"step_type": "run_command", "detail": "uv run pytest", "ok": True, "error": ""}),
        )
        display.handle_agy_event(
            "step_done",
            json.dumps({"step_type": "run_command", "detail": "agy models", "ok": False, "error": "denied"}),
        )
        display.handle_agy_event("done", "ok")

    out = buf.getvalue()
    assert "● Using Antigravity CLI... (gemini-4-hydrogen-medium · lyra)" in out
    assert "○ Thought for 2.4s (Inspecting test suite)" in out
    assert "● Ran (uv run pytest)" in out
    assert "● Ran (agy models) failed" in out
