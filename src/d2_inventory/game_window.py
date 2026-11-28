from dataclasses import dataclass

import numpy as np
from PIL import Image
from Xlib import X, display
from Xlib.xobject.drawable import Window

WINDOW_TITLE = "Diablo II: Resurrected"


@dataclass(frozen=True)
class Point:
    x: int
    y: int


# Handle to the D2R XWayland window. Pointer positions and pixel grabs are in layout coordinates: the window scaled to
# reference_height, so a layout measured at one resolution fits any window of the same aspect ratio.
class GameWindow:
    def __init__(self, reference_height: int, title: str = WINDOW_TITLE) -> None:
        self._display = display.Display()
        window = _find_window(self._display.screen().root, title)
        if window is None:
            raise RuntimeError(f"No window titled {title!r}. Start D2R (it must run under XWayland, not Wine's Wayland driver).")
        geometry = window.get_geometry()
        self._window: Window = window
        self.pixel_width: int = geometry.width
        self.pixel_height: int = geometry.height
        self.scale: float = geometry.height / reference_height
        self.width: int = round(geometry.width / self.scale)
        self.height: int = reference_height

    # Pointer position in layout coordinates, or None when the pointer is outside the window.
    def pointer(self) -> Point | None:
        reply = self._window.query_pointer()
        if not (0 <= reply.win_x < self.pixel_width and 0 <= reply.win_y < self.pixel_height):
            return None
        return Point(int(reply.win_x / self.scale), int(reply.win_y / self.scale))

    # RGB pixels of a region in layout coordinates, clipped to the window and resampled to the layout's size.
    def grab(self, left: int = 0, top: int = 0, width: int | None = None, height: int | None = None) -> np.ndarray:
        left, top = max(0, left), max(0, top)
        width = min(self.width if width is None else width, self.width - left)
        height = min(self.height if height is None else height, self.height - top)
        if width <= 0 or height <= 0:
            raise ValueError(f"Region ({left}, {top}, {width}x{height}) lies outside the {self.width}x{self.height} layout.")
        pixel_left, pixel_top = round(left * self.scale), round(top * self.scale)
        pixel_width = min(round((left + width) * self.scale), self.pixel_width) - pixel_left
        pixel_height = min(round((top + height) * self.scale), self.pixel_height) - pixel_top
        raw = self._window.get_image(pixel_left, pixel_top, pixel_width, pixel_height, X.ZPixmap, 0xFFFFFFFF)
        rgb = np.frombuffer(raw.data, dtype=np.uint8).reshape(pixel_height, pixel_width, 4)[..., 2::-1]
        if (pixel_width, pixel_height) == (width, height):
            return rgb.copy()
        return np.asarray(Image.fromarray(rgb).resize((width, height), Image.Resampling.LANCZOS))


def _find_window(parent: Window, title: str) -> Window | None:
    for child in parent.query_tree().children:
        if child.get_wm_name() == title:
            return child
        found = _find_window(child, title)
        if found is not None:
            return found
    return None
