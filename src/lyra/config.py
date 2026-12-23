"""Configuration and persona prompt builder for Lyra."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path


@dataclass
class LyraConfig:
    """Runtime configuration for Lyra."""

    model: str = field(default_factory=lambda: os.environ.get("LYRA_MODEL", "qwen3.5:9b"))
    agy_model: str = field(
        default_factory=lambda: os.environ.get("LYRA_AGY_MODEL", "gemini-4-hydrogen-medium")
    )
    think: bool = False
    ollama_host: str = field(
        default_factory=lambda: os.environ.get("LYRA_OLLAMA_HOST", "http://127.0.0.1:11434")
    )
    whisper_model: str = field(
        default_factory=lambda: os.environ.get(
            "LYRA_WHISPER_MODEL", "mlx-community/whisper-small-mlx"
        )
    )
    language: str = "auto"  # "auto" | "en" | "id"
    mute: bool = False
    text_only: bool = False
    confirm_all: bool = False
    max_history_messages: int = 12
    max_tool_steps: int = 4
    memory_file: Path = field(default_factory=lambda: Path.home() / ".lyra" / "memory.txt")
    speech_rate: int = 185
    voice_style: str = field(default_factory=lambda: os.environ.get("LYRA_VOICE_STYLE", "anime"))
    voices_dir: Path = field(default_factory=lambda: Path.home() / ".lyra" / "voices")


def load_memory(memory_file: Path) -> str:
    """Read saved personal facts from disk, returning empty string if missing."""
    try:
        if memory_file.exists():
            return memory_file.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return ""


def build_system_prompt(
    memory_text: str = "",
    preferred_lang: str = "auto",
    include_tools: bool = True,
) -> str:
    """Build a compact, KV-cache-friendly system prompt anchored to the turn's language."""
    prompt = (
        "You are Lyra, a warm, sharp female private assistant created by Cylast on his MacBook.\n"
        "- Be natural and concise (1–3 sentences for normal chat). No clichés, no stage directions, and no emojis by default."
    )

    if include_tools:
        prompt += (
            "\n- Use native tools directly for apps, web, Safari, WhatsApp, desktop, files, and memory "
            "(open_app, search_web, safari_control, whatsapp_send, desktop_control, read_file, write_file, remember_fact); "
            "use delegate_to_antigravity only for complex coding or multi-step project tasks."
        )

    cleaned_memory = memory_text.strip()
    if cleaned_memory:
        prompt += f"\n\nMemory:\n{cleaned_memory}"

    if preferred_lang == "id":
        prompt += "\n\nRespond strictly in natural Indonesian using 'aku' and 'kamu'."
    elif preferred_lang == "en":
        prompt += "\n\nRespond strictly in natural English."
    else:
        prompt += "\n\nMatch Cylast's language (natural English, or natural Indonesian with 'aku'/'kamu')."

    return prompt
