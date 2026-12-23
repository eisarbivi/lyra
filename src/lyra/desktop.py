"""Launcher for the native macOS Lyra Desktop App."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import webbrowser

from lyra.desktop_server import DesktopHTTPServer, DesktopSession


def find_desktop_binary() -> Path | None:
    """Locate the compiled macOS `lyra-desktop` / `Lyra.app` binary."""
    candidates = [
        Path(sys.executable).resolve().parent / "lyra-desktop",
        Path.home() / "Applications" / "Lyra.app" / "Contents" / "MacOS" / "Lyra",
        Path("/Applications/Lyra.app/Contents/MacOS/Lyra"),
    ]
    for candidate in candidates:
        if candidate.exists() and os.access(candidate, os.X_OK):
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    """Launch the native Lyra Desktop window, or fall back to browser mode."""
    extra_args = list(argv) if argv is not None else sys.argv[1:]
    binary = find_desktop_binary()
    if binary is not None:
        env = os.environ.copy()
        env.setdefault("LYRA_PYTHON", sys.executable)
        os.execvpe(str(binary), [str(binary), *extra_args], env)

    # Browser fallback if native shell binary hasn't been compiled yet.
    session = DesktopSession(overlay_enabled=True)
    server = DesktopHTTPServer(session=session, port=0)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/?token={server.token}"
    print(f"Lyra Desktop running at {url} (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        session.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
