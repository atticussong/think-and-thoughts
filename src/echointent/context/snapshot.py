"""Sub-15ms structured screen context snapshot with native Windows Win32 fast path."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, field
import re
import sys
import time


_TOKEN_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|[\u4e00-\u9fff]{2,}")


@dataclass(frozen=True)
class WorkspaceContext:
    """Lightweight structured context extracted from the user's active focus."""

    platform_name: str = "windows"
    app_name: str = ""
    window_title: str = ""
    focused_text: str = ""
    symbols: tuple[str, ...] = field(default_factory=tuple)
    ui_actions: tuple[str, ...] = field(default_factory=tuple)
    clipboard_preview: str = ""
    capture_latency_ms: float = 0.0

    def all_anchor_tokens(self) -> set[str]:
        """Collect normalized identifier, number, and CJK tokens available on screen."""
        pool: set[str] = set()
        sources = [
            self.app_name,
            self.window_title,
            self.focused_text,
            self.clipboard_preview,
            *self.symbols,
            *self.ui_actions,
        ]
        for text in sources:
            if not text:
                continue
            for raw in _TOKEN_PATTERN.findall(text):
                lower = raw.lower()
                pool.add(lower)
                # Also split snake_case and camelCase identifiers into sub-anchors
                for part in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)|\d+", raw):
                    if len(part) >= 2:
                        pool.add(part.lower())
        return pool


def _read_windows_foreground_title() -> str:
    """Zero-dependency Win32 user32.dll foreground window title lookup (< 1 ms)."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def _read_windows_clipboard_text(max_chars: int = 160) -> str:
    """Zero-dependency Win32 CF_UNICODETEXT clipboard peek (< 2 ms)."""
    CF_UNICODETEXT = 13
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]

    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.GetClipboardData.restype = ctypes.c_void_p

    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            text = ctypes.wstring_at(ptr)
            return text.strip()[:max_chars]
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def capture_live_context() -> WorkspaceContext:
    """Capture active window title and clipboard anchors natively (< 5 ms on Windows)."""
    t0 = time.perf_counter()
    plat = sys.platform

    if plat == "win32":
        title = _read_windows_foreground_title()
        clip = _read_windows_clipboard_text()
        parts = [p.strip() for p in title.split(" - ") if p.strip()]
        app_name = parts[-1] if parts else "WindowsApp"
        symbols = tuple(_TOKEN_PATTERN.findall(title)[:16])
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return WorkspaceContext(
            platform_name="windows",
            app_name=app_name,
            window_title=title,
            symbols=symbols,
            clipboard_preview=clip,
            capture_latency_ms=elapsed_ms,
        )

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return WorkspaceContext(
        platform_name=plat,
        app_name="HeadlessOrPOSIX",
        window_title="",
        capture_latency_ms=elapsed_ms,
    )
