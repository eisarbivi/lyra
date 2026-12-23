"""Interactive hybrid voice + text CLI for Lyra."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import select
import sys
import time
from typing import Any

from rich.console import Console
from rich.markdown import Markdown
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from lyra import __version__
from lyra.agent import LyraAgent
from lyra.config import LyraConfig, load_memory
from lyra.language import detect_language
from lyra.overlay import OverlayBridge, play_chime
from lyra.permissions import (
    classify_permission_reply,
    detect_session_permission_change,
    format_natural_permission_prompt,
)
from lyra.stt import VoiceRecorder, WhisperSTT, download_stt_model
from lyra.tools import ToolExecutor
from lyra.tts import NeuralTTS, VALID_VOICE_STYLES, ensure_neural_voices
from lyra.ui import ThinkingDisplay, format_action_line, format_thought_line

console = Console()

_LOGO_ROWS: tuple[dict[int, str], ...] = (
    {0: "#6366F1", 1: "#7C5CFF"},
    {0: "#7C5CFF", 1: "#9B5CF6"},
    {0: "#A855F7", 1: "#C855E8"},
    {0: "#D946EF", 1: "#EC4899", 5: "#FFA372"},
    {1: "#EC4899", 2: "#F472B6", 3: "#FB7185", 4: "#FF8A7A", 5: "#FFB36B"},
)


def format_cwd(path: Path | None = None) -> str:
    """Format a directory path cleanly using ~ when inside the home directory."""
    resolved = (path or Path.cwd()).resolve()
    home = Path.home().resolve()
    if resolved == home:
        return "~"
    if resolved.is_relative_to(home):
        return f"~/{resolved.relative_to(home)}"
    return str(resolved)


def build_lyra_logo() -> list[Text]:
    """Build the 5-row gradient pixel-art 'L' logo for Lyra CLI."""
    rows: list[Text] = []
    for row_map in _LOGO_ROWS:
        line = Text()
        for col in range(6):
            color = row_map.get(col)
            if color:
                line.append("  ", style=f"on {color}")
            else:
                line.append("  ")
        rows.append(line)
    return rows


def render_header(target_console: Console, config: LyraConfig, tts: NeuralTTS) -> None:
    """Render the borderless Antigravity-style header with the pixel-art 'L' logo."""
    logo = build_lyra_logo()
    meta: list[Text] = [
        Text(f"Lyra CLI {__version__}", style="bold #7C6CFF"),
        Text(f"Cylast ({config.model} · Local)", style="#B0B7C3"),
        Text(tts.describe(), style="#B0B7C3"),
        Text(format_cwd(), style="#8A93A2"),
        Text(""),
    ]

    grid = Table.grid(padding=(0, 3))
    grid.add_column(no_wrap=True)
    grid.add_column(no_wrap=True)
    for logo_row, meta_row in zip(logo, meta):
        grid.add_row(logo_row, meta_row)

    target_console.print()
    target_console.print(grid)
    target_console.print()


def _enter_pressed() -> bool:
    """Non-blocking check for Enter on stdin while in live voice mode."""
    if not sys.stdin.isatty():
        return False
    try:
        fd = sys.stdin.fileno()
        readable, _, _ = select.select([fd], [], [], 0)
        if readable:
            os.read(fd, 1024)
            return True
    except (OSError, ValueError, AttributeError):
        return False
    return False


def _drain_stdin() -> None:
    """Drain any buffered keystrokes from stdin after exiting live voice mode."""
    if not sys.stdin.isatty():
        return
    try:
        fd = sys.stdin.fileno()
        while True:
            readable, _, _ = select.select([fd], [], [], 0)
            if not readable:
                break
            chunk = os.read(fd, 1024)
            if not chunk:
                break
    except (OSError, ValueError, AttributeError):
        pass


def _check_live_stop(stop_requested: list[bool]) -> bool:
    """Sticky check for whether Enter has been pressed to exit live voice mode."""
    if stop_requested[0]:
        return True
    if _enter_pressed():
        stop_requested[0] = True
        return True
    return False


def _make_confirm_fn(
    active_display: list[ThinkingDisplay | None],
    tts: NeuralTTS,
    recorder: VoiceRecorder,
    stt: WhisperSTT,
    config: LyraConfig,
    executor_ref: list[ToolExecutor | None],
    last_lang: list[str],
    overlay: OverlayBridge,
    live_active: list[bool],
    live_stop_requested: list[bool] | None = None,
) -> Any:
    stop_flag = live_stop_requested if live_stop_requested is not None else [False]

    def _confirm(tool_name: str, args: dict[str, Any]) -> bool:
        display = active_display[0]
        if display is not None:
            display.pause()
        try:
            lang = last_lang[0]
            question, detail = format_natural_permission_prompt(tool_name, args, lang=lang)
            console.print()
            console.print(Markdown(question))
            if detail:
                for line in detail.splitlines():
                    console.print(f"  [#8A93A2]{line}[/#8A93A2]")
            console.print()

            stop_check = (lambda: _check_live_stop(stop_flag)) if live_active[0] else None
            try:
                tts.speak(question, lang=lang, stop_check=stop_check)
            except KeyboardInterrupt:
                console.print("[#8A93A2](Speech interrupted)[/#8A93A2]")

            if live_active[0] and stop_flag[0]:
                return False

            reply = ""
            if live_active[0] and not config.text_only:
                play_chime("Tink")
                overlay.set_mode("listen")
                console.print("[#8A93A2]▸ Listening for approval...[/#8A93A2]")
                try:
                    audio = recorder.record_until_silence(
                        start_timeout=10.0,
                        stop_check=stop_check,
                    )
                finally:
                    overlay.set_mode("off")
                if stop_flag[0]:
                    return False
                if audio.size > 0:
                    reply, _ = stt.transcribe(audio, language=config.language)
                    if reply:
                        console.print(f"[bold #7C6CFF]> {reply}[/bold #7C6CFF]")
            else:
                try:
                    reply = console.input("[bold #7C6CFF]> [/bold #7C6CFF]").strip()
                except (EOFError, KeyboardInterrupt):
                    console.print()
                    return False

                if not reply and not config.text_only:
                    play_chime("Tink")
                    overlay.set_mode("listen")
                    console.print("[#8A93A2]▸ Listening...[/#8A93A2]")
                    try:
                        audio = recorder.record_until_silence(start_timeout=10.0)
                    finally:
                        overlay.set_mode("off")
                    if audio.size > 0:
                        reply, _ = stt.transcribe(audio, language=config.language)
                        if reply:
                            console.print(f"[bold #7C6CFF]> {reply}[/bold #7C6CFF]")

            intent = classify_permission_reply(reply)
            if intent == "allow_session":
                if executor_ref[0] is not None:
                    executor_ref[0].auto_approve_session = True
                msg = (
                    "Siap — aku nggak akan minta izin lagi selama sesi ini."
                    if lang == "id"
                    else "Got it — I won't ask for permission for the rest of this session."
                )
                console.print(f"[#8A93A2]▸ {msg}[/#8A93A2]")
                return True
            return intent == "allow_once"
        finally:
            if display is not None:
                display.resume()

    return _confirm


def _run_turn(
    user_text: str,
    input_lang: str | None,
    config: LyraConfig,
    agent: LyraAgent,
    executor: ToolExecutor,
    tts: NeuralTTS,
    last_lang: list[str],
    active_display: list[ThinkingDisplay | None],
    stop_check: Any = None,
) -> bool:
    """Process one user turn through LyraAgent and speak the response. Returns True if interrupted."""
    if config.language in ("en", "id"):
        last_lang[0] = config.language
    else:
        last_lang[0] = detect_language(user_text, fallback=input_lang or last_lang[0])

    perm_change = detect_session_permission_change(user_text)
    if perm_change is True and not executor.auto_approve_session:
        executor.auto_approve_session = True
        console.print("[#8A93A2]▸ Auto-approve enabled for this session.[/#8A93A2]")
    elif perm_change is False and executor.auto_approve_session:
        executor.auto_approve_session = False
        console.print("[#8A93A2]▸ Permission prompts re-enabled.[/#8A93A2]")

    console.print()
    with ThinkingDisplay(console, label="Thinking...") as display:
        active_display[0] = display

        def _on_tool(name: str, tool_args: dict[str, Any], result: str) -> None:
            ok = not result.startswith(("Error:", "Cancelled:"))
            if name == "open_app":
                display.commit_action(
                    "Opened",
                    detail=str(tool_args.get("app_name", "")),
                    ok=ok,
                    failed_suffix=not ok,
                )
            elif name == "search_web":
                display.commit_action(
                    "Searched",
                    detail=str(tool_args.get("query", "")),
                    ok=ok,
                    failed_suffix=not ok,
                )
            elif name == "safari_control":
                act = str(tool_args.get("action", "read_active"))
                det = str(tool_args.get("query") or act)
                display.commit_action(
                    "Safari",
                    detail=det,
                    ok=ok,
                    failed_suffix=not ok,
                )
            elif name == "whatsapp_send":
                display.commit_action(
                    "Messaged WhatsApp",
                    detail=str(tool_args.get("recipient", "")),
                    ok=ok,
                    failed_suffix=not ok,
                )
            elif name == "desktop_control":
                act = str(tool_args.get("action", ""))
                val = str(tool_args.get("value", ""))
                display.commit_action(
                    "Desktop",
                    detail=f"{act} {val}".strip(),
                    ok=ok,
                    failed_suffix=not ok,
                )
            elif name == "read_file":
                display.commit_action(
                    "Explored",
                    detail=str(tool_args.get("path", "")),
                    ok=ok,
                    failed_suffix=not ok,
                )
            elif name == "write_file":
                display.commit_action(
                    "Edited",
                    detail=str(tool_args.get("path", "")),
                    ok=ok,
                    failed_suffix=not ok,
                )
            elif name == "remember_fact":
                display.commit_action(
                    "Remembered",
                    detail=str(tool_args.get("fact", "")),
                    ok=ok,
                    failed_suffix=not ok,
                )
            elif name == "delegate_to_antigravity":
                if result.startswith(("Cancelled:", "Error:", "Antigravity CLI error:", "Antigravity CLI timed out")):
                    preview = result.splitlines()[0][:64]
                    display.commit_action(
                        "Using Antigravity CLI...",
                        detail=preview,
                        ok=False,
                        failed_suffix=True,
                    )

        try:
            reply, reply_lang = agent.chat(
                user_text,
                input_lang=input_lang,
                on_tool_event=_on_tool,
                on_thinking=display.append_thinking,
                on_step_thought=lambda dur, thought: display.commit_thought(dur, thought),
            )
            step_elapsed = float(
                agent.last_stats.get("step_elapsed_s") or agent.last_stats.get("elapsed_s", 0.0)
            )
            thought_preview = str(agent.last_stats.get("thought") or "")
            display.commit_thought(elapsed_s=step_elapsed, preview=thought_preview)
        finally:
            active_display[0] = None

    console.print()
    console.print(Markdown(reply))
    console.print()

    try:
        return tts.speak(reply, lang=reply_lang, stop_check=stop_check)
    except KeyboardInterrupt:
        console.print("[#8A93A2](Speech interrupted)[/#8A93A2]")
        return False


def _run_live_conversation(
    config: LyraConfig,
    agent: LyraAgent,
    executor: ToolExecutor,
    recorder: VoiceRecorder,
    stt: WhisperSTT,
    tts: NeuralTTS,
    overlay: OverlayBridge,
    last_lang: list[str],
    active_display: list[ThinkingDisplay | None],
    live_active: list[bool],
    live_stop_requested: list[bool] | None = None,
) -> None:
    """Run continuous hands-free voice conversation until the user presses Enter again."""
    stop_flag = live_stop_requested if live_stop_requested is not None else [False]
    stop_flag[0] = False
    stop_check = lambda: _check_live_stop(stop_flag)

    live_active[0] = True
    console.print(
        "[bold #7C6CFF]▸ Live voice mode ON[/bold #7C6CFF] "
        "[#8A93A2]— just talk naturally. Press Enter anytime to stop.[/#8A93A2]"
    )
    first_listen = True
    try:
        while True:
            if stop_check():
                break

            if first_listen:
                play_chime("Pop")
                first_listen = False

            overlay.set_mode("listen")
            console.print("[#8A93A2]▸ Listening... (press Enter to stop)[/#8A93A2]")
            try:
                audio = recorder.record_until_silence(
                    start_timeout=15.0,
                    stop_check=stop_check,
                )
            except Exception as exc:
                console.print(f"[red]Microphone error:[/red] {exc}")
                break
            finally:
                overlay.set_mode("off")

            if stop_check():
                break
            if audio.size == 0:
                continue

            console.print("[#8A93A2]▸ Transcribing...[/#8A93A2]")
            try:
                spoken_text, detected_lang = stt.transcribe(audio, language=config.language)
            except Exception as exc:
                console.print(f"[red]Transcription error:[/red] {exc}")
                continue

            if stop_check():
                break
            if not spoken_text:
                continue

            console.print(f"[bold #7C6CFF]> {spoken_text}[/bold #7C6CFF]")
            interrupted = _run_turn(
                user_text=spoken_text,
                input_lang=detected_lang,
                config=config,
                agent=agent,
                executor=executor,
                tts=tts,
                last_lang=last_lang,
                active_display=active_display,
                stop_check=stop_check,
            )
            if interrupted or stop_check():
                break

            # Brief echo-guard pause before opening the mic for the next sentence.
            for _ in range(6):
                if stop_check():
                    return
                time.sleep(0.05)
    except KeyboardInterrupt:
        console.print()
    finally:
        overlay.set_mode("off")
        _drain_stdin()
        stop_flag[0] = False
        live_active[0] = False
        console.print("[#8A93A2]▸ Live voice mode OFF.[/#8A93A2]")


def _print_help() -> None:
    console.print(
        "[bold #7C6CFF]Commands:[/bold #7C6CFF]\n"
        "  [bold]Enter[/bold]          Start/stop Live Voice Conversation mode\n"
        "  [bold]/voice[/bold]         Toggle voice input mode\n"
        "  [bold]/mute[/bold]          Disable spoken replies\n"
        "  [bold]/unmute[/bold]        Enable spoken replies\n"
        "  [bold]/voice-style[/bold]   Set voice preset: anime | cute | natural | mac\n"
        "  [bold]/permissions[/bold]   View or set session permissions: auto | ask\n"
        "  [bold]/lang <mode>[/bold]   Set language: auto | en | id\n"
        "  [bold]/model <name>[/bold]  Switch Ollama model (e.g. qwen3.5:9b)\n"
        "  [bold]/think[/bold]         Toggle model thinking mode\n"
        "  [bold]/agy <task>[/bold]    Hand off a complex task to Antigravity CLI\n"
        "  [bold]/glow[/bold]          Test glowing purple screen outline\n"
        "  [bold]/memory[/bold]        Show saved personal memory\n"
        "  [bold]/clear[/bold]         Reset current chat history\n"
        "  [bold]/quit[/bold]          Exit Lyra"
    )


def _handle_slash_command(
    raw: str,
    config: LyraConfig,
    agent: LyraAgent,
    tts: NeuralTTS,
    executor: ToolExecutor,
    overlay: OverlayBridge,
    glow_test_state: list[bool],
    active_display: list[ThinkingDisplay | None] | None = None,
) -> bool:
    """Process a slash command. Returns False if the CLI should exit."""
    parts = raw.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip().lower() if len(parts) > 1 else ""
    raw_arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/quit", "/exit"):
        return False
    if cmd == "/help":
        _print_help()
    elif cmd == "/voice":
        config.text_only = not config.text_only
        state = "OFF (text-only)" if config.text_only else "ON (press Enter for live voice)"
        console.print(f"[#8A93A2]Voice input: {state}[/#8A93A2]")
    elif cmd == "/mute":
        tts.enabled = False
        console.print("[#8A93A2]Spoken replies muted.[/#8A93A2]")
    elif cmd == "/unmute":
        tts.enabled = True
        console.print("[#8A93A2]Spoken replies unmuted.[/#8A93A2]")
    elif cmd == "/voice-style":
        if arg in VALID_VOICE_STYLES:
            config.voice_style = arg
            tts.style = arg
            console.print(f"[#8A93A2]Voice preset: {tts.describe()}[/#8A93A2]")
        else:
            console.print(f"[yellow]Usage: /voice-style {' | '.join(VALID_VOICE_STYLES)}[/yellow]")
    elif cmd == "/permissions":
        if arg in ("auto", "on", "yes"):
            executor.auto_approve_session = True
            console.print("[#8A93A2]Auto-approve enabled for this session.[/#8A93A2]")
        elif arg in ("ask", "off", "no"):
            executor.auto_approve_session = False
            console.print("[#8A93A2]Permission prompts enabled.[/#8A93A2]")
        else:
            state = "auto (no prompts this session)" if executor.auto_approve_session else "ask before changes"
            console.print(f"[#8A93A2]Permissions: {state} (use /permissions auto | ask)[/#8A93A2]")
    elif cmd == "/lang":
        if arg in ("auto", "en", "id"):
            config.language = arg
            console.print(f"[#8A93A2]Language mode: {arg}[/#8A93A2]")
        else:
            console.print("[yellow]Usage: /lang auto | en | id[/yellow]")
    elif cmd == "/model":
        if raw_arg:
            config.model = raw_arg
            console.print(f"[#8A93A2]Switched Ollama model to {raw_arg}[/#8A93A2]")
        else:
            console.print(f"[#8A93A2]Current model: {config.model}[/#8A93A2]")
    elif cmd == "/think":
        config.think = not config.think
        state = "ON (deeper reasoning, slower)" if config.think else "OFF (fast voice mode)"
        console.print(f"[#8A93A2]Thinking mode: {state}[/#8A93A2]")
    elif cmd == "/agy":
        if not raw_arg:
            console.print("[yellow]Usage: /agy <task>[/yellow]")
        else:
            console.print()
            with ThinkingDisplay(console, label="Using Antigravity CLI...") as display:
                if active_display is not None:
                    active_display[0] = display
                try:
                    result = executor.execute("delegate_to_antigravity", {"task": raw_arg})
                finally:
                    if active_display is not None:
                        active_display[0] = None
            console.print()
            console.print(Markdown(result))
            console.print()
            try:
                tts.speak(result, lang=detect_language(result, fallback="en"))
            except KeyboardInterrupt:
                console.print("[#8A93A2](Speech interrupted)[/#8A93A2]")
    elif cmd == "/glow":
        glow_test_state[0] = not glow_test_state[0]
        overlay.set_mode("control" if glow_test_state[0] else "off")
        state = "ON" if glow_test_state[0] else "OFF"
        console.print(f"[#8A93A2]Purple screen outline: {state}[/#8A93A2]")
    elif cmd == "/memory":
        mem = load_memory(config.memory_file)
        console.print(mem if mem else "[dim]No saved memories yet.[/dim]")
    elif cmd == "/clear":
        agent.reset()
        console.print("[#8A93A2]Conversation history cleared.[/#8A93A2]")
    else:
        console.print(f"[yellow]Unknown command '{cmd}'. Type /help for options.[/yellow]")
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lyra",
        description="Lyra — efficient bilingual (EN/ID) local voice & Antigravity assistant",
    )
    parser.add_argument("--model", default=None, help="Ollama model name (default: qwen3.5:9b)")
    parser.add_argument(
        "--think",
        action="store_true",
        help="Enable model thinking mode (slower, deeper reasoning)",
    )
    parser.add_argument(
        "--whisper-model",
        default=None,
        help="mlx-whisper HF repo (default: mlx-community/whisper-small-mlx)",
    )
    parser.add_argument(
        "--lang",
        choices=["auto", "en", "id"],
        default="auto",
        help="Language preference (default: auto)",
    )
    parser.add_argument("--text", action="store_true", help="Disable mic input (text-only mode)")
    parser.add_argument("--mute", action="store_true", help="Disable spoken TTS replies")
    parser.add_argument(
        "--no-overlay",
        action="store_true",
        help="Disable native glowing purple screen outline",
    )
    parser.add_argument(
        "--confirm-all",
        action="store_true",
        help="Confirm all tool invocations",
    )
    parser.add_argument("--rate", type=int, default=185, help="Speech rate in WPM (default: 185)")
    parser.add_argument(
        "--voice-style",
        choices=list(VALID_VOICE_STYLES),
        default=None,
        help="Voice preset: anime (default), cute, natural, or mac",
    )
    parser.add_argument(
        "--app",
        action="store_true",
        help="Launch the native Lyra Desktop App instead of the terminal CLI",
    )
    parser.add_argument(
        "--download-voices",
        action="store_true",
        help="Download offline neural voice models (~205 MB) and exit",
    )
    parser.add_argument(
        "--download-stt",
        action="store_true",
        help="Download offline Whisper STT model (~460 MB) and exit",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.app:
        from lyra.desktop import main as desktop_main

        forward: list[str] = []
        if args.mute:
            forward.append("--mute")
        if args.no_overlay:
            forward.append("--no-overlay")
        return desktop_main(forward)

    config = LyraConfig(
        language=args.lang,
        mute=args.mute,
        text_only=args.text,
        confirm_all=args.confirm_all,
        speech_rate=args.rate,
        think=args.think,
    )
    if args.model:
        config.model = args.model
    if args.whisper_model:
        config.whisper_model = args.whisper_model
    if args.voice_style:
        config.voice_style = args.voice_style

    if args.download_voices or args.download_stt:
        if args.download_voices:
            ensure_neural_voices(
                config.voices_dir,
                progress_fn=lambda msg: console.print(f"[#7C6CFF]{msg}[/#7C6CFF]"),
            )
            console.print(f"[green]Neural voices ready in {config.voices_dir}[/green]")
        if args.download_stt:
            console.print(f"[#7C6CFF]Downloading STT model {config.whisper_model}...[/#7C6CFF]")
            stt_path = download_stt_model(config.whisper_model)
            console.print(f"[green]STT model ready at {stt_path}[/green]")
        return 0

    active_display: list[ThinkingDisplay | None] = [None]
    last_lang: list[str] = [config.language if config.language in ("en", "id") else "en"]
    executor_ref: list[ToolExecutor | None] = [None]
    live_active: list[bool] = [False]
    live_stop_requested: list[bool] = [False]
    glow_test_state: list[bool] = [False]

    overlay = OverlayBridge(enabled=not args.no_overlay)
    overlay.start()

    tts = NeuralTTS(
        voices_dir=config.voices_dir,
        style=config.voice_style,
        enabled=not config.mute,
        rate=config.speech_rate,
    )
    recorder = VoiceRecorder()
    stt = WhisperSTT(model_name=config.whisper_model)

    def _on_agy_event(kind: str, text: str) -> None:
        display = active_display[0]
        if display is not None:
            display.handle_agy_event(kind, text)
            return
        if kind == "switch":
            console.print(format_action_line("Using Antigravity CLI...", detail=text, accent="#7C5CFF"))
        elif kind == "thought_done":
            tmp = ThinkingDisplay(console)
            tmp.handle_agy_event(kind, text)
        elif kind == "step_done":
            tmp = ThinkingDisplay(console)
            tmp.handle_agy_event(kind, text)

    executor = ToolExecutor(
        memory_file=config.memory_file,
        confirm_fn=_make_confirm_fn(
            active_display=active_display,
            tts=tts,
            recorder=recorder,
            stt=stt,
            config=config,
            executor_ref=executor_ref,
            last_lang=last_lang,
            overlay=overlay,
            live_active=live_active,
            live_stop_requested=live_stop_requested,
        ),
        confirm_all=config.confirm_all,
        on_control_state=lambda active: overlay.set_mode("control" if active else "off"),
        on_agy_event=_on_agy_event,
        agy_model=config.agy_model,
    )
    executor_ref[0] = executor
    agent = LyraAgent(config=config, executor=executor)

    render_header(console, config, tts)
    hint = (
        "Type a message · /help for commands"
        if config.text_only
        else "Press Enter for Live Voice Conversation · or type a message · /help for commands"
    )
    console.print(f"[#8A93A2]{hint}[/#8A93A2]")
    if config.voice_style != "mac" and (not tts.has_en_model() or not tts.has_id_model()):
        console.print(
            "[yellow]Tip: Run `lyra --download-voices` (~205 MB) to enable offline neural anime voices.[/yellow]"
        )

    try:
        while True:
            console.print(Rule(style="#4B5263"))
            try:
                user_input = console.input("[bold #7C6CFF]> [/bold #7C6CFF]").strip()
            except EOFError:
                console.print()
                break
            except KeyboardInterrupt:
                console.print("\n[#8A93A2]Interrupted. Type /quit to exit.[/#8A93A2]")
                continue

            if not user_input:
                if config.text_only:
                    continue
                _run_live_conversation(
                    config=config,
                    agent=agent,
                    executor=executor,
                    recorder=recorder,
                    stt=stt,
                    tts=tts,
                    overlay=overlay,
                    last_lang=last_lang,
                    active_display=active_display,
                    live_active=live_active,
                    live_stop_requested=live_stop_requested,
                )
                continue

            if user_input.startswith("/"):
                if not _handle_slash_command(
                    user_input,
                    config,
                    agent,
                    tts,
                    executor,
                    overlay,
                    glow_test_state,
                    active_display=active_display,
                ):
                    break
                continue

            _run_turn(
                user_text=user_input,
                input_lang=None,
                config=config,
                agent=agent,
                executor=executor,
                tts=tts,
                last_lang=last_lang,
                active_display=active_display,
            )
    finally:
        overlay.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
