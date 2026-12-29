"""Windows clipboard observer for ClickFix indicators.

The monitor keeps only a fingerprint of the last seen text so it can skip
unchanged polls. Unrelated clipboard contents are not stored. Clearing is
opt-in and off by default.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any

from monster_ai.modules.guardian.clickfix.detector import ClickFixDetector, DetectionResult
from monster_ai.modules.guardian.clickfix.redact import fingerprint_text

ClipboardReader = Callable[[], str]
ClipboardClearer = Callable[[], None]


def read_windows_clipboard() -> str:
    if sys.platform != "win32":
        return ""
    import ctypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    cf_unicode = 13
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(cf_unicode)
        if not handle:
            return ""
        locked = kernel32.GlobalLock(handle)
        if not locked:
            return ""
        try:
            return ctypes.wstring_at(locked)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def clear_windows_clipboard() -> None:
    if sys.platform != "win32":
        return
    import ctypes

    user32 = ctypes.windll.user32
    if not user32.OpenClipboard(None):
        return
    try:
        user32.EmptyClipboard()
    finally:
        user32.CloseClipboard()


class ClipboardMonitor:
    def __init__(
        self,
        detector: ClickFixDetector,
        *,
        reader: ClipboardReader | None = None,
        clearer: ClipboardClearer | None = None,
        clear_on_detect: bool = False,
        warn: Callable[[DetectionResult], None] | None = None,
    ) -> None:
        self.detector = detector
        self.reader = reader or read_windows_clipboard
        self.clearer = clearer or clear_windows_clipboard
        self.clear_on_detect = bool(clear_on_detect)
        self.warn = warn
        self._last_fingerprint = ""

    def poll_once(self) -> DetectionResult | None:
        text = self.reader() or ""
        fingerprint = fingerprint_text(text)
        if fingerprint == self._last_fingerprint:
            return None
        self._last_fingerprint = fingerprint
        if not text.strip():
            return None
        result = self.detector.analyze(text, source="clipboard", log=False)
        if result.verdict == "no":
            # Unrelated clipboard text is discarded after this poll.
            return result
        cleared = False
        if self.clear_on_detect:
            self.clearer()
            cleared = True
            self._last_fingerprint = fingerprint_text("")
        result.clipboard_cleared = cleared
        if self.detector.logger is not None:
            self.detector.logger.log(
                {
                    "source": "clipboard",
                    "verdict": result.verdict,
                    "action": result.recommended_action,
                    "indicators": result.indicators,
                    "kb_ids": result.kb_ids,
                    "excerpt": result.excerpt,
                    "clipboard_cleared": cleared,
                }
            )
        if self.warn:
            self.warn(result)
        else:
            print(
                f"[ClickFix] {result.verdict}: {', '.join(result.indicators) or 'indicator'} "
                f"— {result.recommended_action}",
                flush=True,
            )
        return result

    def status(self) -> dict[str, Any]:
        return {
            "platform": sys.platform,
            "windows_clipboard": sys.platform == "win32",
            "clear_on_detect": self.clear_on_detect,
            "stores_clipboard_history": False,
        }
