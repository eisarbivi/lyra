"""Tests for language detection, normalization, and speech text cleaning."""

from lyra.language import clean_for_speech, detect_language, normalize_language


def test_normalize_language_variants() -> None:
    assert normalize_language("id") == "id"
    assert normalize_language("id_ID") == "id"
    assert normalize_language("ms") == "id"
    assert normalize_language("Indonesian") == "id"
    assert normalize_language("en_US") == "en"
    assert normalize_language(None) == "en"


def test_detect_language_english_and_indonesian() -> None:
    assert detect_language("Please open Safari and check my Documents folder") == "en"
    assert detect_language("Tolong bukakan aplikasi Catatan dan baca file ini ya") == "id"
    assert detect_language("Halo Lyra, apa kabar hari ini? Bisa bantu saya?") == "id"


def test_detect_language_uses_fallback_when_ambiguous() -> None:
    assert detect_language("12345 !!!", fallback="id") == "id"
    assert detect_language("OK", fallback="id") == "id"
    assert detect_language("OK", fallback="en") == "en"


def test_clean_for_speech_strips_markdown_and_code() -> None:
    raw = (
        "## Summary\n"
        "- Here is **your** [note](https://example.com) in `notes.txt`.\n"
        "```python\nprint('hidden code')\n```\n"
        "Visit https://example.org for more."
    )
    cleaned = clean_for_speech(raw)
    assert "Summary" in cleaned
    assert "Here is your note in notes.txt." in cleaned
    assert "print('hidden code')" not in cleaned
    assert "https://" not in cleaned
    assert "**" not in cleaned
    assert "`" not in cleaned


def test_clean_for_speech_truncates_at_sentence_boundary() -> None:
    text = "First sentence is short. Second sentence goes on for quite a while to exceed the cap."
    cleaned = clean_for_speech(text, max_chars=45)
    assert cleaned == "First sentence is short."


def test_clean_for_speech_strips_emojis_and_skips_emoji_only() -> None:
    assert clean_for_speech("😂🔥✨") == ""
    assert clean_for_speech("👋 ... ! 1️⃣") == ""
    assert clean_for_speech("Hey Cylast! 😊🔥 Ready to go!") == "Hey Cylast! Ready to go!"
