"""Tests for natural bilingual permission classification and prompt formatting."""

from lyra.permissions import (
    classify_permission_reply,
    detect_session_permission_change,
    format_natural_permission_prompt,
)


def test_classify_permission_reply_approvals() -> None:
    for phrase in ("yes", "sure", "go ahead", "no problem", "boleh", "gas", "oke sip", "lanjut"):
        assert classify_permission_reply(phrase) == "allow_once", phrase


def test_classify_permission_reply_denials() -> None:
    for phrase in ("no", "nope", "cancel", "jangan", "gak usah", "batal", ""):
        assert classify_permission_reply(phrase) == "deny", phrase


def test_classify_permission_reply_session_auto_approve() -> None:
    for phrase in (
        "you can do without my permission",
        "don't ask me again",
        "tanpa izin aja untuk sesi ini",
        "gak perlu izin",
    ):
        assert classify_permission_reply(phrase) == "allow_session", phrase


def test_detect_session_permission_change() -> None:
    assert detect_session_permission_change("you can do without my permission") is True
    assert detect_session_permission_change("gak usah tanya lagi buat sesi ini") is True
    assert detect_session_permission_change("ask for my permission again") is False
    assert detect_session_permission_change("minta izin lagi ya") is False
    assert detect_session_permission_change("don't do anything without my permission") is None
    assert detect_session_permission_change("open Safari please") is None


def test_format_natural_permission_prompt_bilingual() -> None:
    agy_en, agy_detail = format_natural_permission_prompt(
        "delegate_to_antigravity",
        {"task": "Fix failing API tests", "working_dir": "~/project"},
        lang="en",
    )
    assert "Antigravity CLI" in agy_en
    assert "dir=~/project" in agy_detail

    agy_id, _ = format_natural_permission_prompt(
        "delegate_to_antigravity",
        {"task": "Bangun landing page"},
        lang="id",
    )
    assert "Antigravity CLI" in agy_id

    write_en, write_detail = format_natural_permission_prompt(
        "write_file",
        {"path": "~/notes.txt", "content": "Meeting at 3pm"},
        lang="en",
    )
    assert "write to `~/notes.txt`" in write_en
    assert write_detail == "Meeting at 3pm"

    append_id, _ = format_natural_permission_prompt(
        "write_file",
        {"path": "~/notes.txt", "content": "More text", "append": True},
        lang="id",
    )
    assert "tambahkan ke `~/notes.txt`" in append_id

    wa_en, wa_detail = format_natural_permission_prompt(
        "whatsapp_send",
        {"recipient": "Budi", "message": "On my way!"},
        lang="en",
    )
    assert "Budi" in wa_en and "WhatsApp" in wa_en
    assert wa_detail == "On my way!"

    wa_id, _ = format_natural_permission_prompt(
        "whatsapp_send",
        {"recipient": "Budi", "message": "Otw ya"},
        lang="id",
    )
    assert "kirim pesan WhatsApp" in wa_id and "Budi" in wa_id
