"""Native macOS Safari, WhatsApp, and Desktop control helpers for Lyra."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
)
_BLOCK_TAGS = {
    "p",
    "div",
    "br",
    "li",
    "tr",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "pre",
    "section",
    "article",
}
_SKIP_TAGS = {"script", "style", "noscript", "svg", "head", "template"}


class _ReadableHTMLParser(HTMLParser):
    """Lightweight stdlib HTML-to-text extractor skipping scripts and styles."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        low = tag.lower()
        if low in _SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and low in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in _SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and low in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._parts.append(data)

    def get_text(self) -> str:
        raw = "".join(self._parts)
        lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in raw.splitlines()]
        cleaned = "\n".join(line for line in lines if line)
        return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def applescript_quote(text: str) -> str:
    """Safely encode a Python string as an AppleScript expression."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    parts = normalized.split("\n")
    encoded = []
    for part in parts:
        escaped = part.replace("\\", "\\\\").replace('"', '\\"')
        encoded.append(f'"{escaped}"')
    return " & linefeed & ".join(encoded)


def run_osascript(script: str, timeout: float = 12.0) -> tuple[bool, str]:
    """Execute an AppleScript snippet and return `(ok, stdout_or_stderr)`."""
    proc = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode == 0:
        return True, proc.stdout.strip()
    detail = (proc.stderr or proc.stdout or f"osascript exit {proc.returncode}").strip()
    return False, detail


def normalize_url(raw: str) -> str:
    """Normalize a URL, bare domain, or search phrase into an HTTP(S) URL."""
    cleaned = raw.strip()
    if not cleaned:
        return ""
    low = cleaned.lower()
    if low.startswith(("http://", "https://")):
        return cleaned
    if " " not in cleaned and "." in cleaned and not cleaned.startswith(".") and len(cleaned) > 2:
        return f"https://{cleaned}"
    return f"https://www.google.com/search?q={urllib.parse.quote_plus(cleaned)}"


def extract_readable_html(html_text: str, max_chars: int = 8000) -> str:
    """Extract readable plain text from raw HTML using Python stdlib."""
    parser = _ReadableHTMLParser()
    parser.feed(html_text)
    parser.close()
    text = parser.get_text()
    if len(text) > max_chars:
        return text[:max_chars] + f"\n... [truncated after {max_chars} chars]"
    return text


def fetch_url_text(url: str, max_chars: int = 8000, timeout: float = 10.0) -> str:
    """Fetch a public HTTP/HTTPS URL and extract readable text."""
    if not url.lower().startswith(("http://", "https://")):
        return ""
    req = urllib.request.Request(url, headers={"User-Agent": _DEFAULT_USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(512 * 1024)
            charset = resp.headers.get_content_charset() or "utf-8"
        decoded = raw.decode(charset, errors="replace")
        return extract_readable_html(decoded, max_chars=max_chars)
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError):
        return ""


def normalize_phone(raw: str) -> str:
    """Normalize a phone string into E.164 digits without `+` (supports local 08 -> 628)."""
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if digits.startswith("08") and 9 <= len(digits) <= 14:
        digits = "62" + digits[1:]
    if 8 <= len(digits) <= 15:
        return digits
    return ""


def resolve_whatsapp_phone(
    recipient: str,
    memory_file: Path | None = None,
) -> tuple[str, str]:
    """Resolve `(display_name, phone_digits)` from direct number, saved memory, or macOS Contacts."""
    cleaned = recipient.strip()
    if not cleaned:
        return "", ""

    if re.fullmatch(r"[\d\s+\-().]{7,20}", cleaned):
        direct = normalize_phone(cleaned)
        if direct:
            return cleaned, direct

    if memory_file is not None and memory_file.exists():
        low_target = cleaned.lower()
        try:
            for line in memory_file.read_text(encoding="utf-8").splitlines():
                clean_line = re.sub(r"^\[\d{4}-\d{2}-\d{2}\]\s*", "", line)
                if low_target in clean_line.lower():
                    for match in re.findall(r"\+?\d[\d\s\-()]{6,18}\d", clean_line):
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", match.strip()):
                            continue
                        phone = normalize_phone(match)
                        if phone:
                            return cleaned, phone
        except OSError:
            pass

    q_name = applescript_quote(cleaned)
    script = (
        'tell application "Contacts"\n'
        f"  set matches to (every person whose name contains {q_name})\n"
        "  if (count of matches) > 0 then\n"
        "    set p to item 1 of matches\n"
        "    if (count of phones of p) > 0 then\n"
        '      return (name of p) & "\\t" & (value of first phone of p)\n'
        "    end if\n"
        "  end if\n"
        '  return ""\n'
        "end tell"
    )
    try:
        ok, out = run_osascript(script, timeout=5.0)
        if ok and "\t" in out:
            matched_name, raw_phone = out.split("\t", 1)
            norm = normalize_phone(raw_phone)
            if norm:
                return matched_name.strip() or cleaned, norm
    except Exception:
        pass

    return cleaned, ""


def _read_clipboard() -> str:
    proc = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=4, check=False)
    return proc.stdout if proc.returncode == 0 else ""


def _write_clipboard(text: str) -> bool:
    proc = subprocess.run(["pbcopy"], input=text, text=True, timeout=4, check=False)
    return proc.returncode == 0


def _coerce_url_list(urls: list[str] | str | None, query: str = "") -> list[str]:
    raw_items: list[str] = []
    if isinstance(urls, list):
        raw_items.extend(str(item) for item in urls)
    elif isinstance(urls, str) and urls.strip():
        parts = re.split(r"[\n,]+", urls)
        raw_items.extend(parts)
    elif query.strip():
        parts = re.split(r"[\n,]+", query)
        raw_items.extend(parts)
    return [u for u in (normalize_url(item) for item in raw_items) if u]


def safari_control(
    action: str = "read_active",
    urls: list[str] | str | None = None,
    query: str = "",
    tab_index: int | None = None,
) -> str:
    """Read active Safari page text, open batch tabs, list tabs, switch tabs, or close tabs."""
    act = (action or "read_active").strip().lower()

    if act == "read_active":
        meta_script = (
            'tell application "Safari"\n'
            '  if (count of windows) = 0 then return "ERROR:NO_WINDOW"\n'
            "  set t to current tab of front window\n"
            '  return (name of t) & linefeed & (URL of t)\n'
            "end tell"
        )
        ok, meta_out = run_osascript(meta_script, timeout=8.0)
        if not ok:
            return f"Error reading Safari: {meta_out}"
        if meta_out == "ERROR:NO_WINDOW":
            return "Error: No Safari window or tab is currently open."

        lines = meta_out.splitlines()
        title = lines[0].strip() if lines else ""
        url = lines[1].strip() if len(lines) > 1 else ""

        js_script = (
            'tell application "Safari"\n'
            '  return do JavaScript "document.body ? document.body.innerText : \'\'" '
            "in current tab of front window\n"
            "end tell"
        )
        js_ok, js_text = run_osascript(js_script, timeout=10.0)
        body_text = re.sub(r"\n{3,}", "\n\n", js_text).strip() if js_ok and js_text.strip() else ""

        if not body_text and url:
            body_text = fetch_url_text(url, max_chars=3500)

        if not body_text:
            note = (
                "Could not extract page text. If this site requires login, enable "
                "Safari -> Settings -> Developer -> 'Allow JavaScript from Apple Events'."
            )
            return f"Title: {title or '(untitled)'}\nURL: {url}\n\n{note}"

        if len(body_text) > 3500:
            body_text = body_text[:3500] + "\n... [truncated after 3500 chars]"
        return f"Title: {title or '(untitled)'}\nURL: {url}\n\n{body_text}"

    if act == "open_tabs":
        resolved_urls = _coerce_url_list(urls, query=query)
        if not resolved_urls:
            return "Error: Provide at least one URL or search query for Safari tabs."

        lines = [
            'tell application "Safari"',
            "  activate",
            "  if (count of windows) = 0 then make new document",
            "  set targetWin to front window",
        ]
        for idx, url in enumerate(resolved_urls):
            q_url = applescript_quote(url)
            if idx == 0:
                lines.extend(
                    [
                        "  set firstTab to current tab of targetWin",
                        "  set firstUrl to URL of firstTab",
                        '  if firstUrl is missing value or firstUrl is "" or firstUrl is "favorites://" then',
                        f"    set URL of firstTab to {q_url}",
                        "  else",
                        f"    set current tab of targetWin to (make new tab at end of tabs of targetWin with properties {{URL:{q_url}}})",
                        "  end if",
                    ]
                )
            else:
                lines.append(
                    f"  set current tab of targetWin to (make new tab at end of tabs of targetWin with properties {{URL:{q_url}}})"
                )
        lines.append("end tell")

        ok, out = run_osascript("\n".join(lines), timeout=15.0)
        if not ok:
            return f"Error opening Safari tabs: {out}"
        return f"Opened {len(resolved_urls)} tab(s) in Safari: {', '.join(resolved_urls)}"

    if act == "list_tabs":
        script = (
            'tell application "Safari"\n'
            '  if (count of windows) = 0 then return ""\n'
            '  set outLines to {}\n'
            "  set idx to 1\n"
            "  repeat with t in tabs of front window\n"
            '    set end of outLines to (idx as string) & ". " & (name of t) & " — " & (URL of t)\n'
            "    set idx to idx + 1\n"
            "  end repeat\n"
            "  set AppleScript's text item delimiters to linefeed\n"
            "  return outLines as string\n"
            "end tell"
        )
        ok, out = run_osascript(script, timeout=8.0)
        if not ok:
            return f"Error listing Safari tabs: {out}"
        return out or "No open tabs in Safari."

    if act == "switch_tab":
        if tab_index is not None and tab_index >= 1:
            script = (
                'tell application "Safari"\n'
                "  activate\n"
                f"  if (count of tabs of front window) < {int(tab_index)} then return \"ERROR:OUT_OF_RANGE\"\n"
                f"  set current tab of front window to tab {int(tab_index)} of front window\n"
                '  return "OK"\n'
                "end tell"
            )
            ok, out = run_osascript(script, timeout=8.0)
            if not ok or out == "ERROR:OUT_OF_RANGE":
                return f"Error: Tab index {tab_index} not found in Safari."
            return f"Switched to Safari tab {tab_index}."

        needle = query.strip()
        if not needle:
            return "Error: Provide tab_index or query to switch Safari tabs."
        q_needle = applescript_quote(needle)
        script = (
            'tell application "Safari"\n'
            "  activate\n"
            "  if (count of windows) = 0 then return \"ERROR:NO_WINDOW\"\n"
            "  repeat with t in tabs of front window\n"
            f"    if (name of t contains {q_needle}) or (URL of t contains {q_needle}) then\n"
            "      set current tab of front window to t\n"
            "      return name of t\n"
            "    end if\n"
            "  end repeat\n"
            '  return "ERROR:NOT_FOUND"\n'
            "end tell"
        )
        ok, out = run_osascript(script, timeout=8.0)
        if not ok or out.startswith("ERROR:"):
            return f"Error: Could not find Safari tab matching '{needle}'."
        return f"Switched to Safari tab: {out}"

    if act == "close_tab":
        if tab_index is not None and tab_index >= 1:
            script = (
                'tell application "Safari"\n'
                f"  close tab {int(tab_index)} of front window\n"
                "end tell"
            )
            ok, out = run_osascript(script, timeout=8.0)
            return f"Closed Safari tab {tab_index}." if ok else f"Error closing tab: {out}"

        if query.strip():
            q_needle = applescript_quote(query.strip())
            script = (
                'tell application "Safari"\n'
                "  repeat with t in tabs of front window\n"
                f"    if (name of t contains {q_needle}) or (URL of t contains {q_needle}) then\n"
                "      set tabName to name of t\n"
                "      close t\n"
                "      return tabName\n"
                "    end if\n"
                "  end repeat\n"
                '  return "ERROR:NOT_FOUND"\n'
                "end tell"
            )
            ok, out = run_osascript(script, timeout=8.0)
            if not ok or out == "ERROR:NOT_FOUND":
                return f"Error: Could not find Safari tab matching '{query}'."
            return f"Closed Safari tab: {out}"

        ok, out = run_osascript('tell application "Safari" to close current tab of front window')
        return "Closed active Safari tab." if ok else f"Error closing active tab: {out}"

    return f"Error: Unknown Safari action '{action}'."


def whatsapp_send(
    recipient: str,
    message: str,
    memory_file: Path | None = None,
) -> str:
    """Open WhatsApp Desktop chat for `recipient`, populate `message`, and press Send."""
    clean_recipient = recipient.strip()
    clean_message = message.strip()
    if not clean_recipient:
        return "Error: WhatsApp recipient cannot be empty."
    if not clean_message:
        return "Error: WhatsApp message cannot be empty."

    display_name, phone = resolve_whatsapp_phone(clean_recipient, memory_file=memory_file)

    if phone:
        url = f"whatsapp://send?phone={phone}&text={urllib.parse.quote(clean_message)}"
        proc = subprocess.run(["open", url], capture_output=True, text=True, timeout=10, check=False)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"open exit {proc.returncode}").strip()
            return f"Error opening WhatsApp: {err}"

        time.sleep(1.2)
        send_script = (
            'tell application "WhatsApp" to activate\n'
            "delay 0.2\n"
            'tell application "System Events"\n'
            '  tell process "WhatsApp"\n'
            "    key code 36\n"
            "  end tell\n"
            "end tell"
        )
        ok, out = run_osascript(send_script, timeout=8.0)
        if ok:
            return f"Sent WhatsApp message to {display_name} (+{phone})."
        return (
            f"Drafted WhatsApp message for {display_name} (+{phone}) — press Enter in "
            f"WhatsApp to send (grant Accessibility permission to Lyra for auto-send: {out})."
        )

    # Search by contact or group name via WhatsApp UI
    prior_clipboard = _read_clipboard()
    try:
        _write_clipboard(display_name)
        search_script = (
            'tell application "WhatsApp" to activate\n'
            "delay 0.45\n"
            'tell application "System Events"\n'
            '  tell process "WhatsApp"\n'
            '    keystroke "f" using {command down}\n'
            "    delay 0.25\n"
            '    keystroke "v" using {command down}\n'
            "    delay 0.75\n"
            "    key code 125\n"
            "    delay 0.12\n"
            "    key code 36\n"
            "  end tell\n"
            "end tell"
        )
        ok, out = run_osascript(search_script, timeout=10.0)
        if not ok:
            return (
                f"Error: Could not search WhatsApp for '{display_name}' ({out}). "
                "Grant Accessibility permission to Lyra or save their phone number with remember_fact."
            )

        time.sleep(0.35)
        _write_clipboard(clean_message)
        paste_send_script = (
            'tell application "System Events"\n'
            '  tell process "WhatsApp"\n'
            '    keystroke "v" using {command down}\n'
            "    delay 0.2\n"
            "    key code 36\n"
            "  end tell\n"
            "end tell"
        )
        ok, out = run_osascript(paste_send_script, timeout=8.0)
        if not ok:
            return f"Drafted message in clipboard for '{display_name}', but send failed ({out})."
        return f"Sent WhatsApp message to {display_name}."
    finally:
        _write_clipboard(prior_clipboard)


def desktop_control(action: str, value: str = "", target: str = "") -> str:
    """Control core macOS desktop utilities: windows, clipboard, audio, media, appearance, notes."""
    act = (action or "").strip().lower()
    val = value.strip()
    tgt = target.strip()

    if act == "frontmost_app":
        script = (
            'tell application "System Events"\n'
            "  set frontProc to first application process whose frontmost is true\n"
            "  set appName to name of frontProc\n"
            '  set winTitle to ""\n'
            "  try\n"
            "    set winTitle to name of front window of frontProc\n"
            "  end try\n"
            '  return appName & " — " & winTitle\n'
            "end tell"
        )
        ok, out = run_osascript(script)
        return out if ok else f"Error inspecting frontmost app: {out}"

    if act == "clipboard_read":
        clip = _read_clipboard()
        if not clip:
            return "(clipboard is empty)"
        return clip[:8000] + ("\n... [truncated after 8000 chars]" if len(clip) > 8000 else "")

    if act == "clipboard_write":
        if not value:
            return "Error: Clipboard content cannot be empty."
        _write_clipboard(value)
        return f"Copied {len(value)} chars to clipboard."

    if act == "volume":
        low = val.lower()
        if not low:
            ok, out = run_osascript("return get volume settings")
            return out if ok else f"Error reading volume: {out}"
        if low == "mute":
            ok, out = run_osascript("set volume with output muted")
            return "Muted system volume." if ok else f"Error muting volume: {out}"
        if low == "unmute":
            ok, out = run_osascript("set volume without output muted")
            return "Unmuted system volume." if ok else f"Error unmuting volume: {out}"
        if low in ("up", "down"):
            delta = 15 if low == "up" else -15
            script = (
                "set curVol to output volume of (get volume settings)\n"
                f"set nextVol to curVol + ({delta})\n"
                "if nextVol > 100 then set nextVol to 100\n"
                "if nextVol < 0 then set nextVol to 0\n"
                "set volume output volume nextVol\n"
                "return nextVol as string"
            )
            ok, out = run_osascript(script)
            return f"Set volume to {out}%." if ok else f"Error adjusting volume: {out}"
        try:
            lvl = max(0, min(100, int(low.rstrip("%"))))
        except ValueError:
            return f"Error: Invalid volume value '{value}'."
        ok, out = run_osascript(f"set volume output volume {lvl}")
        return f"Set volume to {lvl}%." if ok else f"Error setting volume: {out}"

    if act == "brightness":
        low = val.lower()
        code = 144 if low == "up" else 145 if low == "down" else None
        if code is None:
            return "Error: Brightness value must be 'up' or 'down'."
        script = (
            'tell application "System Events"\n'
            f"  repeat 2 times\n    key code {code}\n  end repeat\n"
            "end tell"
        )
        ok, out = run_osascript(script)
        return f"Adjusted brightness {low}." if ok else f"Error adjusting brightness: {out}"

    if act == "dark_mode":
        low = val.lower() or "toggle"
        if low in ("on", "dark", "true"):
            expr = "true"
        elif low in ("off", "light", "false"):
            expr = "false"
        else:
            expr = "not dark mode"
        script = (
            'tell application "System Events"\n'
            "  tell appearance preferences\n"
            f"    set dark mode to {expr}\n"
            "    return dark mode as string\n"
            "  end tell\n"
            "end tell"
        )
        ok, out = run_osascript(script)
        return f"Dark mode is now {'ON' if out == 'true' else 'OFF'}." if ok else f"Error setting dark mode: {out}"

    if act == "media":
        cmd = (val.lower() or "playpause")
        app_script = (
            'tell application "System Events"\n'
            '  if exists (application process "Spotify") then return "Spotify"\n'
            '  return "Music"\n'
            "end tell"
        )
        ok, player = run_osascript(app_script)
        if not ok or player not in ("Spotify", "Music"):
            player = "Music"
        if cmd == "now_playing":
            script = (
                f'tell application "{player}"\n'
                '  if player state is playing then return (name of current track) & " — " & (artist of current track)\n'
                '  return "Nothing playing"\n'
                "end tell"
            )
            ok, out = run_osascript(script)
            return out if ok else f"Error checking media: {out}"
        cmd_map = {
            "play": "play",
            "pause": "pause",
            "playpause": "playpause",
            "toggle": "playpause",
            "next": "next track",
            "previous": "previous track",
            "prev": "previous track",
        }
        as_cmd = cmd_map.get(cmd)
        if not as_cmd:
            return f"Error: Unknown media command '{val}'."
        ok, out = run_osascript(f'tell application "{player}" to {as_cmd}')
        return f"{player}: {cmd}." if ok else f"Error controlling {player}: {out}"

    if act == "window_tile":
        layout = (val.lower() or "maximize")
        bounds_ok, bounds_str = run_osascript(
            'tell application "Finder" to get bounds of window of desktop'
        )
        if bounds_ok and "," in bounds_str:
            parts = [int(p.strip()) for p in bounds_str.split(",")[:4]]
            _, _, sw, sh = parts
        else:
            sw, sh = 1440, 900

        top = 25
        usable_h = max(300, sh - top)
        rects = {
            "left": (0, top, sw // 2, usable_h),
            "right": (sw // 2, top, sw - sw // 2, usable_h),
            "maximize": (0, top, sw, usable_h),
            "full": (0, top, sw, usable_h),
            "center": (sw // 6, top + usable_h // 10, (sw * 2) // 3, (usable_h * 4) // 5),
            "top_left": (0, top, sw // 2, usable_h // 2),
            "top_right": (sw // 2, top, sw // 2, usable_h // 2),
            "bottom_left": (0, top + usable_h // 2, sw // 2, usable_h // 2),
            "bottom_right": (sw // 2, top + usable_h // 2, sw // 2, usable_h // 2),
        }
        if layout not in rects:
            return f"Error: Unknown window layout '{layout}'."
        wx, wy, ww, wh = rects[layout]
        target_clause = (
            f"application process {applescript_quote(tgt)}"
            if tgt
            else "first application process whose frontmost is true"
        )
        script = (
            'tell application "System Events"\n'
            f"  tell ({target_clause})\n"
            "    set win to front window\n"
            f"    set position of win to {{{wx}, {wy}}}\n"
            f"    set size of win to {{{ww}, {wh}}}\n"
            "    return name of it\n"
            "  end tell\n"
            "end tell"
        )
        ok, out = run_osascript(script)
        return f"Tiled {out or tgt or 'active window'} ({layout})." if ok else f"Error tiling window: {out}"

    if act == "create_note":
        title = tgt or "Lyra Note"
        body_text = value.strip() or title
        html_body = f"<h1>{title}</h1><p>{body_text.replace(chr(10), '<br>')}</p>"
        script = (
            'tell application "Notes"\n'
            "  activate\n"
            f'  tell account "iCloud"\n'
            f"    make new note at folder \"Notes\" with properties {{body:{applescript_quote(html_body)}}}\n"
            "  end tell\n"
            "end tell"
        )
        ok, out = run_osascript(script, timeout=10.0)
        if not ok:
            fallback_script = (
                'tell application "Notes"\n'
                f"  make new note with properties {{body:{applescript_quote(html_body)}}}\n"
                "end tell"
            )
            ok, out = run_osascript(fallback_script, timeout=10.0)
        return f"Created Apple Note: {title}" if ok else f"Error creating Note: {out}"

    if act == "notify":
        title = applescript_quote(tgt or "Lyra")
        body = applescript_quote(val or "Done")
        ok, out = run_osascript(f"display notification {body} with title {title}")
        return "Displayed macOS notification." if ok else f"Error showing notification: {out}"

    return f"Error: Unknown desktop_control action '{action}'."
