"""Bridge to the native macOS glowing screen outline helper."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from typing import Any, Iterator, Literal

OverlayMode = Literal["off", "listen", "control"]


def find_overlay_binary() -> Path | None:
    """Locate compiled `lyra-overlay` alongside Python or on PATH."""
    venv_candidate = Path(sys.executable).resolve().parent / "lyra-overlay"
    if venv_candidate.exists() and os.access(venv_candidate, os.X_OK):
        return venv_candidate
    on_path = shutil.which("lyra-overlay")
    return Path(on_path) if on_path else None


def play_chime(sound: str = "Pop") -> None:
    """Play a subtle non-blocking macOS feedback sound."""
    sound_file = Path(f"/System/Library/Sounds/{sound}.aiff")
    if not sound_file.exists():
        return
    try:
        subprocess.Popen(
            ["/usr/bin/afplay", str(sound_file)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


class OverlayBridge:
    """Manages `lyra-overlay` stdin glow commands ('off', 'listen', 'control')."""

    def __init__(
        self,
        enabled: bool = True,
        binary_path: Path | None = None,
        popen_fn: Any = subprocess.Popen,
    ) -> None:
        self.enabled = enabled
        self.binary_path = binary_path or find_overlay_binary()
        self._popen_fn = popen_fn
        self._proc: Any | None = None
        self._lock = threading.Lock()
        self._current_mode: OverlayMode = "off"

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> bool:
        """Spawn the native overlay helper if enabled and available."""
        if not self.enabled or self.binary_path is None:
            return False
        if self.is_running:
            return True

        try:
            self._proc = self._popen_fn(
                [str(self.binary_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            return True
        except OSError:
            self._proc = None
            return False

    def set_mode(self, mode: OverlayMode) -> None:
        """Set the overlay border state ('off', 'listen', or 'control')."""
        self._current_mode = mode
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                return
            try:
                proc.stdin.write(f"glow {mode}\n")
                proc.stdin.flush()
            except OSError:
                pass

    @contextmanager
    def control_context(self) -> Iterator[None]:
        """Show the glowing purple border while executing a laptop-control block."""
        self.set_mode("control")
        try:
            yield
        finally:
            self.set_mode("off")

    def stop(self) -> None:
        """Shut down the overlay helper cleanly."""
        with self._lock:
            proc = self._proc
            self._proc = None
            if proc is not None and proc.poll() is None:
                try:
                    if proc.stdin is not None:
                        proc.stdin.write("quit\n")
                        proc.stdin.flush()
                    proc.wait(timeout=1.5)
                except Exception:
                    try:
                        proc.terminate()
                        proc.wait(timeout=1.0)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
