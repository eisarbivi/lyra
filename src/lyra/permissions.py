"""Natural bilingual permission prompts and conversational intent classification."""

from __future__ import annotations

import re
from typing import Any, Literal

PermissionIntent = Literal["allow_once", "allow_session", "deny"]

_SESSION_ALLOW_PATTERNS = (
    "without my permission",
    "without permission",
    "without asking",
    "don't ask",
    "dont ask",
    "do not ask",
    "no need to ask",
    "stop asking",
    "always allow",
    "auto approve",
    "auto-approve",
    "skip permission",
    "no permission needed",
    "for this session",
    "do it freely",
    "trust you",
    "tanpa izin",
    "tanpa persetujuan",
    "tanpa tanya",
    "gak usah tanya",
    "ga usah tanya",
    "nggak usah tanya",
    "tidak usah tanya",
    "gak perlu izin",
    "ga perlu izin",
    "nggak perlu izin",
    "tidak perlu izin",
    "gak usah minta izin",
    "ga usah minta izin",
    "nggak usah minta izin",
    "langsung aja semua",
    "otomatis aja",
    "bebas aja",
)

_SESSION_REVOKE_PATTERNS = (
    "ask for my permission",
    "ask my permission",
    "require permission",
    "need my permission",
    "minta izin lagi",
    "tanya dulu lagi",
)

_POSITIVE_IDIOM_PATTERNS = (
    "no problem",
    "no worries",
    "not a problem",
    "why not",
    "gak masalah",
    "ga masalah",
    "nggak masalah",
    "tidak masalah",
    "gapapa",
    "gak apa",
    "ga apa",
    "nggak apa",
    "tidak apa",
)

_DENY_PATTERNS = (
    "never mind",
    "nevermind",
    "hold on",
    "do not",
    "gak usah",
    "ga usah",
    "nggak usah",
    "cancel",
    "abort",
    "decline",
    "reject",
    "jangan",
    "batalin",
    "batal",
    "tunggu",
    "tolak",
    "enggak",
    "nggak",
    "tidak",
    "bukan",
    "don't",
    "dont",
    "nope",
    "skip",
    "stop",
    "deny",
    "wait",
    "nah",
    "gak",
    "no",
    "ga",
    "n",
)

_ALLOW_PATTERNS = (
    "sounds good",
    "looks good",
    "of course",
    "all right",
    "fine by me",
    "go for it",
    "go ahead",
    "carry on",
    "you can",
    "create it",
    "write it",
    "save it",
    "open it",
    "make it",
    "run it",
    "go on",
    "do it",
    "confirmed",
    "definitely",
    "absolutely",
    "silahkan",
    "lanjutkan",
    "jalankan",
    "buat aja",
    "simpan aja",
    "buka aja",
    "tulis aja",
    "ya udah",
    "yaudah",
    "gaskeun",
    "gas",
    "lakukan",
    "silakan",
    "approved",
    "approve",
    "confirm",
    "proceed",
    "alright",
    "mantap",
    "setuju",
    "monggo",
    "please",
    "lanjut",
    "boleh",
    "tentu",
    "pasti",
    "jalan",
    "great",
    "okay",
    "sure",
    "fine",
    "yeah",
    "cool",
    "siap",
    "aman",
    "baik",
    "yes",
    "yep",
    "yup",
    "bet",
    "iya",
    "yap",
    "yoi",
    "oke",
    "sip",
    "acc",
    "bisa",
    "ya",
    "ok",
    "y",
    "k",
)


def _compile_phrase_regex(phrases: tuple[str, ...]) -> re.Pattern[str]:
    ordered = sorted(phrases, key=len, reverse=True)
    body = "|".join(re.escape(p) for p in ordered)
    return re.compile(rf"(?<!\w)(?:{body})(?!\w)")


_SESSION_ALLOW_RE = _compile_phrase_regex(_SESSION_ALLOW_PATTERNS)
_SESSION_REVOKE_RE = _compile_phrase_regex(_SESSION_REVOKE_PATTERNS)
_POSITIVE_IDIOM_RE = _compile_phrase_regex(_POSITIVE_IDIOM_PATTERNS)
_DENY_RE = _compile_phrase_regex(_DENY_PATTERNS)
_ALLOW_RE = _compile_phrase_regex(_ALLOW_PATTERNS)
_NEGATED_WITHOUT_RE = re.compile(r"(?<!\w)(?:don't do|dont do|never do|jangan lakukan)(?!\w)")


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def classify_permission_reply(text: str) -> PermissionIntent:
    """Classify a natural user reply as 'allow_once', 'allow_session', or 'deny'."""
    norm = _normalize_text(text)
    if not norm:
        return "deny"

    if _NEGATED_WITHOUT_RE.search(norm) and "without" in norm:
        return "deny"

    if _SESSION_ALLOW_RE.search(norm):
        return "allow_session"

    if _POSITIVE_IDIOM_RE.search(norm):
        return "allow_once"

    if _DENY_RE.search(norm):
        return "deny"

    if _ALLOW_RE.search(norm):
        return "allow_once"

    return "deny"


def detect_session_permission_change(text: str) -> bool | None:
    """Detect whether a user message enables (True) or re-enables (False) permission prompts."""
    norm = _normalize_text(text)
    if not norm:
        return None

    if _SESSION_REVOKE_RE.search(norm):
        return False

    if _NEGATED_WITHOUT_RE.search(norm) and "without" in norm:
        return None

    if _SESSION_ALLOW_RE.search(norm):
        return True

    return None


def format_natural_permission_prompt(
    tool_name: str,
    args: dict[str, Any],
    lang: str = "en",
) -> tuple[str, str]:
    """Return a natural conversational permission question and optional preview detail."""
    is_id = lang == "id"

    if tool_name == "delegate_to_antigravity":
        task = str(args.get("task", "")).strip()
        working_dir = str(args.get("working_dir", "")).strip()
        preview = task[:240] + ("..." if len(task) > 240 else "")
        detail = f"dir={working_dir}\n{preview}" if working_dir else preview
        if is_id:
            return "Tugas ini cukup kompleks—boleh aku serahkan ke Antigravity CLI di background?", detail
        return "This looks complex—mind if I hand it off to Antigravity CLI in the background?", detail

    if tool_name == "whatsapp_send":
        recipient = str(args.get("recipient", "")).strip() or "contact"
        message = str(args.get("message", "")).strip()
        preview = message[:220] + ("..." if len(message) > 220 else "")
        if is_id:
            return f"Boleh aku kirim pesan WhatsApp ini ke **{recipient}**?", preview
        return f"Okay if I send this WhatsApp message to **{recipient}**?", preview

    if tool_name == "write_file":
        path = str(args.get("path", "")).strip() or "file"
        append = bool(args.get("append", False))
        content = str(args.get("content", ""))
        preview = content[:160] + ("..." if len(content) > 160 else "")
        if is_id:
            question = f"Boleh aku tambahkan ke `{path}`?" if append else f"Boleh aku tulis ke `{path}`?"
        else:
            question = f"Okay if I append to `{path}`?" if append else f"Okay if I write to `{path}`?"
        return question, preview

    detail = ", ".join(f"{k}={v!r}" for k, v in args.items())
    if is_id:
        return f"Boleh aku jalankan `{tool_name}`?", detail
    return f"Okay if I run `{tool_name}`?", detail
