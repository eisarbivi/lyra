"""Language normalization, lightweight EN/ID detection, and speech text cleaning."""

from __future__ import annotations

import re

_INDONESIAN_CODES = {"id", "in", "ms", "ind", "indonesian", "malay", "zsm"}
_ENGLISH_CODES = {"en", "eng", "english"}

_ID_WORDS = {
    "yang",
    "dan",
    "di",
    "ke",
    "dari",
    "untuk",
    "dengan",
    "tidak",
    "tak",
    "gak",
    "nggak",
    "bukan",
    "bisa",
    "saya",
    "aku",
    "kamu",
    "anda",
    "ini",
    "itu",
    "sudah",
    "udah",
    "akan",
    "ada",
    "tolong",
    "buka",
    "bukakan",
    "tulis",
    "tuliskan",
    "baca",
    "bacakan",
    "cari",
    "carikan",
    "buat",
    "buatkan",
    "halo",
    "hai",
    "terima",
    "kasih",
    "makasih",
    "ya",
    "iya",
    "mau",
    "lagi",
    "saja",
    "aja",
    "dong",
    "banget",
    "bagaimana",
    "gimana",
    "apa",
    "siapa",
    "dimana",
    "kapan",
    "kenapa",
    "mengapa",
    "silakan",
    "maaf",
    "berhasil",
    "gagal",
    "selesai",
    "catatan",
    "berkas",
    "aplikasi",
    "folder",
    "file",
    "selamat",
    "pagi",
    "siang",
    "sore",
    "malam",
    "boleh",
    "coba",
    "cek",
    "lihat",
    "simpan",
    "ingat",
}

_EN_WORDS = {
    "the",
    "and",
    "is",
    "are",
    "was",
    "were",
    "to",
    "of",
    "in",
    "for",
    "on",
    "with",
    "that",
    "this",
    "have",
    "has",
    "not",
    "you",
    "your",
    "can",
    "will",
    "would",
    "could",
    "please",
    "open",
    "read",
    "write",
    "search",
    "find",
    "create",
    "hello",
    "hi",
    "thanks",
    "thank",
    "sure",
    "done",
    "folder",
    "app",
    "here",
    "what",
    "how",
    "why",
    "when",
    "where",
    "there",
    "it",
    "its",
    "my",
    "me",
    "check",
    "save",
    "remember",
}

_WORD_RE = re.compile(r"[a-zA-Z]+(?:['-][a-zA-Z]+)*")
_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_BULLET_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+\.\s+)", re.MULTILINE)
_KEYCAP_EMOJI_RE = re.compile(r"[0-9#*]\ufe0f?\u20e3")
_EMOJI_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF\uFE0E\uFE0F\u200D\u20E3]+"
)


def normalize_language(code: str | None) -> str:
    """Normalize a language code or name to 'en' or 'id'."""
    if not code:
        return "en"
    cleaned = code.strip().lower().replace("_", "-")
    primary = cleaned.split("-", 1)[0]
    if cleaned in _INDONESIAN_CODES or primary in _INDONESIAN_CODES:
        return "id"
    if cleaned in _ENGLISH_CODES or primary in _ENGLISH_CODES:
        return "en"
    return "en"


def detect_language(text: str, fallback: str = "en") -> str:
    """Detect whether text is primarily Indonesian ('id') or English ('en')."""
    tokens = [tok.lower() for tok in _WORD_RE.findall(text)]
    if not tokens:
        return normalize_language(fallback)

    id_hits = sum(1 for tok in tokens if tok in _ID_WORDS and tok not in _EN_WORDS)
    en_hits = sum(1 for tok in tokens if tok in _EN_WORDS and tok not in _ID_WORDS)

    if id_hits > en_hits and id_hits >= 1:
        return "id"
    if en_hits > id_hits and en_hits >= 1:
        return "en"
    return normalize_language(fallback)


def clean_for_speech(text: str, max_chars: int = 1200) -> str:
    """Strip markdown, code blocks, and URLs so TTS sounds natural."""
    if not text:
        return ""

    cleaned = _CODE_BLOCK_RE.sub(" ", text)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub("", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _BULLET_RE.sub("", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("*", "")
    cleaned = _KEYCAP_EMOJI_RE.sub(" ", cleaned)
    cleaned = _EMOJI_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if not cleaned or not re.search(r"[^\W_]", cleaned):
        return ""

    if len(cleaned) <= max_chars:
        return cleaned

    snippet = cleaned[:max_chars]
    last_punct = max(snippet.rfind("."), snippet.rfind("!"), snippet.rfind("?"))
    if last_punct > max_chars // 2:
        return snippet[: last_punct + 1].strip()

    last_space = snippet.rfind(" ")
    if last_space > 0:
        return snippet[:last_space].strip() + "..."
    return snippet.strip()
