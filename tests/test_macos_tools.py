"""Tests for macOS Safari, WhatsApp, and Desktop automation helpers."""

from pathlib import Path
from unittest.mock import MagicMock, patch

from lyra.macos_tools import (
    applescript_quote,
    desktop_control,
    extract_readable_html,
    normalize_phone,
    normalize_url,
    resolve_whatsapp_phone,
    safari_control,
    whatsapp_send,
)
from lyra.tools import ToolExecutor


def test_url_phone_html_and_applescript_helpers() -> None:
    assert normalize_url("https://openai.com") == "https://openai.com"
    assert normalize_url("github.com/google") == "https://github.com/google"
    assert normalize_url("rust async tutorial") == "https://www.google.com/search?q=rust+async+tutorial"

    assert normalize_phone("+62 812-3456-7890") == "6281234567890"
    assert normalize_phone("0812-3456-7890") == "6281234567890"
    assert normalize_phone("abc") == ""

    html = "<html><head><style>.x{}</style></head><body><h1>Hello</h1><script>bad()</script><p>World &amp; Lyra</p></body></html>"
    assert extract_readable_html(html) == "Hello\nWorld & Lyra"

    quoted = applescript_quote('line "1"\nline 2')
    assert '\\"1\\"' in quoted
    assert " & linefeed & " in quoted


def test_safari_read_active_js_and_http_fallback() -> None:
    with patch(
        "lyra.macos_tools.run_osascript",
        side_effect=[
            (True, "Example Page\nhttps://example.com"),
            (True, "Rendered body content from Safari"),
        ],
    ):
        res = safari_control("read_active")
    assert "Title: Example Page" in res
    assert "URL: https://example.com" in res
    assert "Rendered body content from Safari" in res

    with (
        patch(
            "lyra.macos_tools.run_osascript",
            side_effect=[
                (True, "Fallback Page\nhttps://example.com/article"),
                (False, "Allow JavaScript from Apple Events is off"),
            ],
        ),
        patch("lyra.macos_tools.fetch_url_text", return_value="Fetched article text") as mock_fetch,
    ):
        res_fb = safari_control("read_active")
    mock_fetch.assert_called_once_with("https://example.com/article", max_chars=3500)
    assert "Fetched article text" in res_fb


def test_safari_open_list_switch_close_tabs() -> None:
    scripts: list[str] = []

    def _fake_osa(script: str, timeout: float = 12.0):
        del timeout
        scripts.append(script)
        if "outLines" in script:
            return True, "1. Docs — https://docs.python.org\n2. GitHub — https://github.com"
        if "close tab" in script:
            return True, ""
        return True, "GitHub"

    with patch("lyra.macos_tools.run_osascript", side_effect=_fake_osa):
        opened = safari_control("open_tabs", urls=["github.com", "news.ycombinator.com", "local llm news"])
        listed = safari_control("list_tabs")
        switched = safari_control("switch_tab", query="GitHub")
        closed = safari_control("close_tab", tab_index=2)

    assert "Opened 3 tab(s) in Safari" in opened
    assert "https://github.com" in scripts[0]
    assert "https://news.ycombinator.com" in scripts[0]
    assert "https://www.google.com/search?q=local+llm+news" in scripts[0]
    assert "Docs" in listed
    assert switched == "Switched to Safari tab: GitHub"
    assert closed == "Closed Safari tab 2."


def test_whatsapp_phone_resolution_send_and_confirmation_gate(tmp_path: Path) -> None:
    mem = tmp_path / "memory.txt"
    mem.write_text("[2026-11-23] Mom WhatsApp is 0812-3456-7890\n", encoding="utf-8")

    name_mem, phone_mem = resolve_whatsapp_phone("Mom", memory_file=mem)
    assert (name_mem, phone_mem) == ("Mom", "6281234567890")

    with patch("lyra.macos_tools.run_osascript", return_value=(True, "Alex Doe\t+62 811 2233 4455")):
        name_ct, phone_ct = resolve_whatsapp_phone("Alex", memory_file=mem)
    assert (name_ct, phone_ct) == ("Alex Doe", "6281122334455")

    ok_open = MagicMock(returncode=0, stdout="", stderr="")
    with (
        patch("lyra.macos_tools.subprocess.run", return_value=ok_open) as mock_open,
        patch("lyra.macos_tools.run_osascript", return_value=(True, "")),
        patch("lyra.macos_tools.time.sleep"),
    ):
        sent = whatsapp_send("Mom", "Halo Bu!", memory_file=mem)
    assert sent == "Sent WhatsApp message to Mom (+6281234567890)."
    assert "whatsapp://send?phone=6281234567890&text=Halo%20Bu%21" in mock_open.call_args.args[0][1]

    # Accessibility blocked falls back to graceful drafted message instead of hard error
    with (
        patch("lyra.macos_tools.subprocess.run", return_value=ok_open),
        patch("lyra.macos_tools.run_osascript", return_value=(False, "not allowed assistive access")),
        patch("lyra.macos_tools.time.sleep"),
    ):
        drafted = whatsapp_send("Mom", "Test", memory_file=mem)
    assert drafted.startswith("Drafted WhatsApp message for Mom (+6281234567890)")

    # UI search fallback when no phone number found still restores clipboard
    with (
        patch("lyra.macos_tools.run_osascript", side_effect=[(False, ""), (True, ""), (True, "")]),
        patch("lyra.macos_tools._read_clipboard", return_value="original-clip"),
        patch("lyra.macos_tools._write_clipboard") as mock_clip,
        patch("lyra.macos_tools.time.sleep"),
    ):
        sent_group = whatsapp_send("Family Group", "Dinner at 7", memory_file=mem)
    assert sent_group == "Sent WhatsApp message to Family Group."
    assert mock_clip.call_args_list[-1].args[0] == "original-clip"

    # ToolExecutor must require confirmation before sending WhatsApp
    denied = ToolExecutor(memory_file=mem, confirm_fn=lambda n, a: False)
    res_denied = denied.execute("whatsapp_send", {"recipient": "Mom", "message": "Hi"})
    assert "Cancelled:" in res_denied


def test_desktop_control_actions() -> None:
    with patch("lyra.macos_tools._read_clipboard", return_value="copied snippet"):
        assert desktop_control("clipboard_read") == "copied snippet"

    with patch("lyra.macos_tools._write_clipboard", return_value=True) as mock_write:
        assert "Copied 5 chars" in desktop_control("clipboard_write", value="hello")
    mock_write.assert_called_once_with("hello")

    with patch("lyra.macos_tools.run_osascript", return_value=(True, "55")):
        assert desktop_control("volume", value="55") == "Set volume to 55%."

    with patch("lyra.macos_tools.run_osascript", return_value=(True, "true")):
        assert desktop_control("dark_mode", value="toggle") == "Dark mode is now ON."

    with patch(
        "lyra.macos_tools.run_osascript",
        side_effect=[(True, "0, 0, 1440, 900"), (True, "Safari")],
    ) as mock_osa:
        tiled = desktop_control("window_tile", value="left", target="Safari")
    assert tiled == "Tiled Safari (left)."
    assert "{0, 25}" in mock_osa.call_args_list[1].args[0]
    assert "{720, 875}" in mock_osa.call_args_list[1].args[0]

    with patch("lyra.macos_tools.run_osascript", return_value=(True, "")):
        noted = desktop_control("create_note", value="Buy milk", target="Shopping")
    assert noted == "Created Apple Note: Shopping"
