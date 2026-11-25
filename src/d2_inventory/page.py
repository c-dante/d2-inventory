import io
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from d2_inventory.layout import PAGE_LABEL, PAGE_WIDGET, PERSONAL_TAB, SHARED_TAB, Box

WIDGET_REFERENCE = Path(__file__).parent / "reference" / "page_widget.png"
WIDGET_PIXEL_TOLERANCE = 20
WIDGET_MISMATCH_LIMIT = 0.1
PIXEL_CHANGE = 40
CHANGED_PIXELS = 20
ACTIVE_TAB_BRIGHTNESS = 45.0
ACTIVE_TAB_MARGIN = 15.0
OCR_SCALE = 3
PAGE_NUMBER = re.compile(r"(\d)\s*/\s*(\d)")

Grab = Callable[[Box], np.ndarray]


# Watches the page widget and tabs every poll and keeps the last clearly read stash page, "shared-N" or "personal".
# The label is OCR'd only when the widget matches the clean pager reference; anything obscured leaves the page unchanged.
class PageTracker:
    def __init__(self) -> None:
        self.page: str | None = None
        self.ocr_seconds: list[float] = []
        reference = np.asarray(Image.open(WIDGET_REFERENCE).convert("RGBA")).astype(int)
        self._widget_reference = reference[..., :3]
        self._widget_static = reference[..., 3] > 0
        self._previous_widget: np.ndarray | None = None
        self._read_label: np.ndarray | None = None
        self._read_number: int | None = None

    # Returns True when the last-known page changed. The widget is read only once it holds still for two polls.
    def observe(self, grab: Grab) -> bool:
        widget = grab(PAGE_WIDGET).astype(int)
        stable = self._previous_widget is not None and not _changed(widget, self._previous_widget)
        self._previous_widget = widget
        if not stable:
            return False
        if self._shows_pager(widget):
            number = self._label_number(grab(PAGE_LABEL).astype(int))
            if number is None:
                return False
            page = f"shared-{number}"
        elif _personal_tab_lit(grab(PERSONAL_TAB), grab(SHARED_TAB)):
            page = "personal"
        else:
            return False
        changed = page != self.page
        self.page = page
        return changed

    # The pager's frame and background, which never change between pages, match the reference.
    def _shows_pager(self, widget: np.ndarray) -> bool:
        differs = np.abs(widget - self._widget_reference).max(axis=2)[self._widget_static] > WIDGET_PIXEL_TOLERANCE
        return float(differs.mean()) <= WIDGET_MISMATCH_LIMIT

    def _label_number(self, label: np.ndarray) -> int | None:
        if self._read_label is not None and not _changed(label, self._read_label):
            return self._read_number
        started = time.monotonic()
        text = _ocr_line(label.astype(np.uint8))
        self.ocr_seconds.append(time.monotonic() - started)
        self._read_label, self._read_number = label, _parse_page_number(text)
        return self._read_number


# Static UI renders pixel-identical between frames; a page digit change alters a few hundred pixels.
def _changed(pixels: np.ndarray, other: np.ndarray) -> bool:
    return int((np.abs(pixels - other).max(axis=2) > PIXEL_CHANGE).sum()) > CHANGED_PIXELS


def _personal_tab_lit(personal: np.ndarray, shared: np.ndarray) -> bool:
    brightness = float(personal.mean())
    return brightness >= ACTIVE_TAB_BRIGHTNESS and brightness - float(shared.mean()) >= ACTIVE_TAB_MARGIN


# "Page 2 / 5" -> 2. The D2 font's 1 reads as I, l or |; tooltip text over the label yields None.
def _parse_page_number(text: str) -> int | None:
    match = PAGE_NUMBER.search(text.replace("I", "1").replace("l", "1").replace("|", "1"))
    if match is None:
        return None
    number, total = int(match.group(1)), int(match.group(2))
    return number if 1 <= number <= total else None


def _ocr_line(rgb: np.ndarray) -> str:
    image = Image.fromarray(rgb).convert("L")
    image = ImageOps.invert(image.resize((image.width * OCR_SCALE, image.height * OCR_SCALE), Image.Resampling.LANCZOS))
    png = io.BytesIO()
    image.save(png, format="PNG")
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "--psm", "7", "-c", "tessedit_char_whitelist=Pagel1I|0123456789/ "],
        input=png.getvalue(),
        capture_output=True,
        check=True,
    )
    return result.stdout.decode().strip()
