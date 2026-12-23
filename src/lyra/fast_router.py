"""Deterministic zero-LLM fast router for unambiguous single-step desktop commands."""

from __future__ import annotations

import re
from typing import Any

_MULTI_STEP_RE = re.compile(r"\b(and\s+then|then|after\s+that|lalu|terus|kemudian)\b", re.IGNORECASE)

_OPEN_SAFARI_TABS_RE = re.compile(
    r"^(?:please\s+|tolong\s+)?(?:open|buka|bukain)\s+(.+?)\s+(?:in|on|di)\s+safari[.!?]*$",
    re.IGNORECASE,
)
_OPEN_APP_RE = re.compile(
    r"^(?:please\s+|tolong\s+|can\s+you\s+|could\s+you\s+|bisa\s+)?(?:open|launch|buka|bukain)\s+"
    r"([a-zA-Z0-9][a-zA-Z0-9 ._-]{1,30})(?:\s+app|\s+please|\s+dong|\s+ya)?[.!?]*$",
    re.IGNORECASE,
)
_SEARCH_WEB_RE = re.compile(
    r"^(?:please\s+|tolong\s+)?(?:search|google|cari|cariin)\s+(?:for\s+)?(.+?)"
    r"(?:\s+on\s+google|\s+in\s+browser|\s+di\s+google)?[.!?]*$",
    re.IGNORECASE,
)
_VOL_NUM_RE = re.compile(
    r"^(?:please\s+|tolong\s+)?(?:set\s+|turn\s+|atur\s+)?(?:the\s+)?(?:volume|suara)\s+"
    r"(?:to\s+|ke\s+)?(\d{1,3})\s*%?[.!?]*$",
    re.IGNORECASE,
)
_TILE_RE = re.compile(
    r"^(?:please\s+|tolong\s+)?(?:tile|snap)\s+(?:this\s+|the\s+|active\s+)?(?:window\s+)?"
    r"(?:to\s+(?:the\s+)?)?(left|right|maximize|center|top_left|top_right|bottom_left|bottom_right)[.!?]*$",
    re.IGNORECASE,
)

_NON_APP_WORDS = {
    "file",
    "folder",
    "tab",
    "tabs",
    "link",
    "links",
    "website",
    "page",
    "url",
    "it",
    "this",
    "that",
    "my",
    "the",
    "new",
}


def try_fast_action(user_text: str) -> tuple[str, dict[str, Any]] | None:
    """Match unambiguous single-step commands to `(tool_name, args)` with zero LLM latency."""
    text = user_text.strip()
    if not text or len(text) > 180 or _MULTI_STEP_RE.search(text):
        return None

    low = text.lower().rstrip(".!? ")

    # Volume controls
    m_vol = _VOL_NUM_RE.match(text)
    if m_vol:
        return "desktop_control", {"action": "volume", "value": m_vol.group(1)}
    if low in ("mute", "mute volume", "mute sound", "bisukan", "bisukan suara"):
        return "desktop_control", {"action": "volume", "value": "mute"}
    if low in ("unmute", "unmute volume", "unmute sound"):
        return "desktop_control", {"action": "volume", "value": "unmute"}
    if low in ("volume up", "turn up volume", "turn up the volume", "louder", "kerasin suara", "naikin suara"):
        return "desktop_control", {"action": "volume", "value": "up"}
    if low in ("volume down", "turn down volume", "turn down the volume", "quieter", "kecilin suara", "turunin suara"):
        return "desktop_control", {"action": "volume", "value": "down"}

    # Appearance / brightness
    if low in ("dark mode", "enable dark mode", "turn on dark mode", "mode gelap", "aktifkan mode gelap"):
        return "desktop_control", {"action": "dark_mode", "value": "dark"}
    if low in ("light mode", "enable light mode", "turn off dark mode", "mode terang", "aktifkan mode terang"):
        return "desktop_control", {"action": "dark_mode", "value": "light"}
    if low in ("toggle dark mode", "switch dark mode", "ganti mode gelap"):
        return "desktop_control", {"action": "dark_mode", "value": "toggle"}
    if low in ("brightness up", "brighter", "turn up brightness", "terangin layar"):
        return "desktop_control", {"action": "brightness", "value": "up"}
    if low in ("brightness down", "dimmer", "turn down brightness", "redupin layar"):
        return "desktop_control", {"action": "brightness", "value": "down"}

    # Media controls
    if low in ("play music", "resume music", "play song", "putar musik"):
        return "desktop_control", {"action": "media", "value": "play"}
    if low in ("pause music", "stop music", "pause song", "jeda musik"):
        return "desktop_control", {"action": "media", "value": "pause"}
    if low in ("next song", "next track", "skip song", "skip track", "lagu selanjutnya"):
        return "desktop_control", {"action": "media", "value": "next"}
    if low in ("previous song", "prev song", "previous track", "lagu sebelumnya"):
        return "desktop_control", {"action": "media", "value": "previous"}
    if low in ("what's playing", "whats playing", "now playing", "lagu apa ini"):
        return "desktop_control", {"action": "media", "value": "now_playing"}

    # Window tiling & active app
    if low in ("maximize window", "maximize this window"):
        return "desktop_control", {"action": "window_tile", "value": "maximize"}
    m_tile = _TILE_RE.match(text)
    if m_tile:
        return "desktop_control", {"action": "window_tile", "value": m_tile.group(1).lower()}
    if low in ("what app am i on", "what app am i using", "active app", "frontmost app", "lagi buka app apa"):
        return "desktop_control", {"action": "frontmost_app"}

    # Safari tabs quick actions
    if low in ("list safari tabs", "show safari tabs", "safari tabs", "lihat tab safari"):
        return "safari_control", {"action": "list_tabs"}
    if low in ("close safari tab", "close this safari tab", "close active safari tab", "tutup tab safari"):
        return "safari_control", {"action": "close_tab"}

    m_tabs = _OPEN_SAFARI_TABS_RE.match(text)
    if m_tabs:
        raw_targets = m_tabs.group(1).strip()
        parts = [p.strip() for p in re.split(r"\s*(?:,|\band\b|\bdan\b)\s*", raw_targets) if p.strip()]
        if parts:
            return "safari_control", {"action": "open_tabs", "urls": parts}

    # Direct open app (single app name, not a URL/file/multi-clause)
    m_open = _OPEN_APP_RE.match(text)
    if m_open:
        candidate = m_open.group(1).strip()
        words = candidate.lower().split()
        if (
            words
            and "and" not in words
            and "dan" not in words
            and "." not in candidate
            and words[0] not in _NON_APP_WORDS
        ):
            return "open_app", {"app_name": candidate}

    # Direct web search
    m_search = _SEARCH_WEB_RE.match(text)
    if m_search:
        query = m_search.group(1).strip()
        if query and not any(tok in query.lower() for tok in ("file", "folder", "safari tab")):
            return "search_web", {"query": query}

    return None
