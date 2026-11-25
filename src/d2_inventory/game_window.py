from dataclasses import dataclass

import numpy as np
from Xlib import X, display
from Xlib.xobject.drawable import Window

WINDOW_TITLE = "Diablo II: Resurrected"


@dataclass(frozen=True)
class Point:
    x: int
    y: int


# Handle to the D2R XWayland window: pointer position and pixel grabs, both in window coordinates.
class GameWindow:
    def __init__(self, title: str = WINDOW_TITLE) -> None:
        self._display = display.Display()
        window = _find_window(self._display.screen().root, title)
        if window is None:
            raise RuntimeError(f"No window titled {title!r}. Start D2R (it must run under XWayland, not Wine's Wayland driver).")
        geometry = window.get_geometry()
        self._window: Window = window
        self.width: int = geometry.width
        self.height: int = geometry.height

    # Pointer position relative to the window, or None when the pointer is outside it.
    def pointer(self) -> Point | None:
        reply = self._window.query_pointer()
        if not (0 <= reply.win_x < self.width and 0 <= reply.win_y < self.height):
            return None
        return Point(reply.win_x, reply.win_y)

    # RGB pixels of a region, clipped to the window.
    def grab(self, left: int = 0, top: int = 0, width: int | None = None, height: int | None = None) -> np.ndarray:
        left, top = max(0, left), max(0, top)
        width = min(self.width if width is None else width, self.width - left)
        height = min(self.height if height is None else height, self.height - top)
        if width <= 0 or height <= 0:
            raise ValueError(f"Region ({left}, {top}, {width}x{height}) lies outside the {self.width}x{self.height} window.")
        raw = self._window.get_image(left, top, width, height, X.ZPixmap, 0xFFFFFFFF)
        bgrx = np.frombuffer(raw.data, dtype=np.uint8).reshape(height, width, 4)
        return bgrx[..., 2::-1].copy()


def _find_window(parent: Window, title: str) -> Window | None:
    for child in parent.query_tree().children:
        if child.get_wm_name() == title:
            return child
        found = _find_window(child, title)
        if found is not None:
            return found
    return None
