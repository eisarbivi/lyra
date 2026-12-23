"""Tests for Lyra's streamlined toolset: Antigravity delegation and persistent memory."""

import io
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from lyra.tools import TOOL_SCHEMAS, ToolExecutor, select_tools_for_message


def test_select_tools_for_message_routes_minimally() -> None:
    assert select_tools_for_message("hello") == []
    assert select_tools_for_message("apa kabar hari ini?") == []
    assert [t["function"]["name"] for t in select_tools_for_message("summarize this Safari page")] == [
        "safari_control"
    ]
    assert [t["function"]["name"] for t in select_tools_for_message("send whatsapp to Mom")] == [
        "whatsapp_send"
    ]
    assert [t["function"]["name"] for t in select_tools_for_message("set volume to 50")] == [
        "desktop_control"
    ]
    assert [t["function"]["name"] for t in select_tools_for_message("remember I like matcha")] == [
        "remember_fact"
    ]
    assert [t["function"]["name"] for t in select_tools_for_message("open Safari")] == [
        "open_app",
        "safari_control",
    ]


def test_tool_schemas_only_exposes_lean_surface() -> None:
    names = [item["function"]["name"] for item in TOOL_SCHEMAS]
    assert names == [
        "open_app",
        "search_web",
        "safari_control",
        "whatsapp_send",
        "desktop_control",
        "read_file",
        "write_file",
        "remember_fact",
        "delegate_to_antigravity",
    ]


def test_open_app_and_search_web_run_without_confirmation(tmp_path: Path) -> None:
    called: list[str] = []
    executor = ToolExecutor(
        memory_file=tmp_path / "mem.txt",
        confirm_fn=lambda n, a: (called.append(n), True)[1],
    )

    ok_proc = MagicMock(returncode=0, stdout="", stderr="")
    with patch("lyra.tools.subprocess.run", return_value=ok_proc) as mock_run:
        res_alias = executor.execute("open_app", {"app_name": "chrome"})
        res_exact = executor.execute("open_app", {"app_name": "Calculator"})
        res_query = executor.execute("search_web", {"query": "weather jakarta"})
        res_url = executor.execute("search_web", {"query": "https://example.com"})

    assert res_alias == "Opened Google Chrome."
    assert res_exact == "Opened Calculator."
    assert res_query == "Opened browser for: weather jakarta"
    assert res_url == "Opened browser for: https://example.com"
    assert called == []
    cmds = [call.args[0] for call in mock_run.call_args_list]
    assert cmds[0] == ["open", "-a", "Google Chrome"]
    assert cmds[1] == ["open", "-a", "Calculator"]
    assert cmds[2] == ["open", "https://www.google.com/search?q=weather+jakarta"]
    assert cmds[3] == ["open", "https://example.com"]


def test_read_and_write_file_tools_and_confirmation(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    prompts: list[tuple[str, dict]] = []

    executor_allow = ToolExecutor(
        memory_file=tmp_path / "mem.txt",
        confirm_fn=lambda n, a: (prompts.append((n, a)), True)[1],
    )
    res_write = executor_allow.execute("write_file", {"path": str(target), "content": "Hello"})
    res_append = executor_allow.execute(
        "write_file",
        {"path": str(target), "content": " Lyra", "append": True},
    )
    res_read = executor_allow.execute("read_file", {"path": str(target)})
    res_missing = executor_allow.execute("read_file", {"path": str(tmp_path / "missing.txt")})

    assert "Wrote 5 chars" in res_write
    assert "Appended to" in res_append
    assert res_read == "Hello Lyra"
    assert "File not found" in res_missing
    assert [name for name, _ in prompts] == ["write_file", "write_file"]

    executor_deny = ToolExecutor(memory_file=tmp_path / "mem.txt", confirm_fn=lambda n, a: False)
    res_denied = executor_deny.execute("write_file", {"path": str(target), "content": "nope"})
    assert "Cancelled:" in res_denied
    assert target.read_text(encoding="utf-8") == "Hello Lyra"


def test_remember_fact_deduplicates_and_auto_runs(tmp_path: Path) -> None:
    mem_file = tmp_path / "memory.txt"
    called: list[str] = []
    executor = ToolExecutor(
        memory_file=mem_file,
        confirm_fn=lambda name, args: (called.append(name), True)[1],
    )

    res1 = executor.execute("remember_fact", {"fact": "Cylast prefers concise replies"})
    res2 = executor.execute("remember_fact", {"fact": "Cylast prefers concise replies"})

    assert "Remembered:" in res1
    assert "Already remembered:" in res2
    assert called == []
    assert "Cylast prefers concise replies" in mem_file.read_text(encoding="utf-8")


def test_delegate_to_antigravity_streams_thinking_and_respects_confirmation(tmp_path: Path) -> None:
    fake_agy = tmp_path / "agy"
    fake_agy.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")

    denied = ToolExecutor(memory_file=tmp_path / "mem.txt", confirm_fn=lambda n, a: False)
    with patch("lyra.tools.subprocess.Popen") as mock_popen:
        res_denied = denied.execute("delegate_to_antigravity", {"task": "Fix tests"})
    assert "Cancelled" in res_denied
    mock_popen.assert_not_called()

    ndjson_stream = io.StringIO(
        "\n".join(
            [
                '{"event":"init","conversation_id":"c1"}',
                '{"event":"step_update","step_update":{"step_index":1,"state":"ACTIVE","step_type":"planner_response","thinking_delta":"Checking files..."}}',
                '{"event":"step_update","step_update":{"step_index":1,"state":"DONE","step_type":"planner_response","duration_seconds":1.2,"usage":{"thinking_tokens":42}}}',
                '{"event":"step_update","step_update":{"step_index":2,"state":"ACTIVE","step_type":"run_command","command":"uv run pytest"}}',
                '{"event":"step_update","step_update":{"step_index":2,"state":"DONE","step_type":"run_command","duration_seconds":0.8}}',
                '{"event":"result","result":{"status":"SUCCESS","response":"Fixed 2 tests."}}',
            ]
        )
        + "\n"
    )

    fake_proc = MagicMock()
    fake_proc.stdout = ndjson_stream
    fake_proc.stderr = io.StringIO("")
    fake_proc.wait.return_value = 0

    events: list[tuple[str, str]] = []
    glow: list[bool] = []
    allowed = ToolExecutor(
        memory_file=tmp_path / "mem.txt",
        confirm_fn=lambda n, a: True,
        on_control_state=glow.append,
        on_agy_event=lambda k, t: events.append((k, t)),
    )

    with (
        patch("lyra.tools.shutil.which", return_value=str(fake_agy)),
        patch("lyra.tools.subprocess.Popen", return_value=fake_proc) as mock_popen,
    ):
        res_ok = allowed.execute(
            "delegate_to_antigravity",
            {"task": "Fix tests", "working_dir": str(tmp_path)},
        )

    assert res_ok == "Fixed 2 tests."
    assert glow == [True, False]
    assert events[0][0] == "switch"
    assert "gemini-4-hydrogen-medium" in events[0][1]
    assert ("thinking", "Checking files...") in events

    thought_done = [json.loads(p) for k, p in events if k == "thought_done"]
    assert len(thought_done) == 1
    assert thought_done[0]["duration_s"] == 1.2
    assert thought_done[0]["thought"] == "Checking files..."
    assert thought_done[0]["thinking_tokens"] == 42

    step_starts = [json.loads(p) for k, p in events if k == "step_start"]
    assert step_starts == [{"step_type": "run_command", "detail": "uv run pytest"}]

    step_dones = [json.loads(p) for k, p in events if k == "step_done"]
    assert step_dones == [
        {"step_type": "run_command", "detail": "uv run pytest", "ok": True, "error": ""}
    ]
    assert events[-1][0] == "done"

    cmd = mock_popen.call_args.args[0]
    assert "--output-format" in cmd and "stream-json" in cmd
    assert "--dangerously-skip-permissions" in cmd
    assert "--mode" not in cmd
    assert "--model" in cmd
    assert cmd[cmd.index("--model") + 1] == "gemini-4-hydrogen-medium"


def test_delegate_to_antigravity_forwards_custom_agy_model(tmp_path: Path) -> None:
    fake_agy = tmp_path / "agy"
    fake_agy.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")

    fake_proc = MagicMock()
    fake_proc.stdout = io.StringIO('{"event":"result","result":{"status":"SUCCESS","response":"Done."}}\n')
    fake_proc.stderr = io.StringIO("")
    fake_proc.wait.return_value = 0

    executor = ToolExecutor(
        memory_file=tmp_path / "mem.txt",
        confirm_fn=lambda n, a: True,
        agy_model="gemini-4-hydrogen-low",
    )
    with (
        patch("lyra.tools.shutil.which", return_value=str(fake_agy)),
        patch("lyra.tools.subprocess.Popen", return_value=fake_proc) as mock_popen,
    ):
        res = executor.execute("delegate_to_antigravity", {"task": "Check status"})

    assert res == "Done."
    cmd = mock_popen.call_args.args[0]
    assert cmd[cmd.index("--model") + 1] == "gemini-4-hydrogen-low"
