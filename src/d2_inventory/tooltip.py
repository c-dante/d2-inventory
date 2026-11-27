import csv
import io
import re
import subprocess
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

from d2_inventory.layout import Box

MIN_BORDER_RUN = 120
MIN_TOOLTIP_HEIGHT = 30
LINE_END_TOLERANCE = 3
OCR_SCALE = 2
FOOTER_PREFIX = "CTRL"
NUMBER_TOKEN = re.compile(r"[+\-(]?[\d@O|\]IQo]+(?:[-/~][\d@O|\]IQo]+)?[%:,)]?")
DIGIT_MISREADS = str.maketrans({"@": "0", "O": "0", "o": "0", "|": "1", "]": "1", "I": "1", "~": "-"})

TEXT_COLORS = {
    "white": (255, 255, 255),
    "gray": (148, 148, 148),
    "blue": (110, 110, 255),
    "yellow": (255, 255, 100),
    "gold": (199, 179, 119),
    "green": (0, 255, 0),
    "orange": (255, 168, 0),
    "red": (255, 77, 77),
}


@dataclass(frozen=True)
class TooltipLine:
    text: str
    raw: str
    color: str


# The tooltip box over an item's centre column: the widest set of grey border lines sharing the same ends
# (top border, footer separator, bottom border). Sides are not required since tooltips clip at screen edges.
def find_tooltip(frame: np.ndarray, center_x: int) -> Box | None:
    border = _border_mask(frame)
    lines = []
    for y in np.nonzero(border[:, center_x])[0]:
        left, right = _run_extent(border[y], center_x)
        if right - left >= MIN_BORDER_RUN:
            lines.append((int(y), left, right))
    boxes = []
    for _, left, right in lines:
        matching = [y for y, other_left, other_right in lines if abs(other_left - left) <= LINE_END_TOLERANCE and abs(other_right - right) <= LINE_END_TOLERANCE]
        if matching[-1] - matching[0] >= MIN_TOOLTIP_HEIGHT:
            top = min(_side_top(border, x, matching[0]) for x in (left, right))
            boxes.append(Box(left, top, right, matching[-1]))
    return max(boxes, key=lambda box: (box.right - box.left) * (box.bottom - box.top), default=None)


# How far a side border climbs from y; reaches the screen top when the tooltip's top border is clipped off.
def _side_top(border: np.ndarray, x: int, y: int) -> int:
    while y > 0 and border[y - 1, x]:
        y -= 1
    return y


# OCR'd tooltip lines with their text colour, footer dropped.
def read_tooltip(frame: np.ndarray, box: Box) -> list[TooltipLine]:
    tooltip = frame[box.top + 2 : box.bottom - 1, box.left + 2 : box.right - 1]
    lines = []
    for raw, (left, top, right, bottom) in _ocr_lines(tooltip):
        text = clean_text(raw)
        if text.upper().startswith(FOOTER_PREFIX):
            continue
        lines.append(TooltipLine(text, raw, _text_color(tooltip[top:bottom, left:right])))
    return lines


# Undo the D2 font's systematic misreads: o drawn as a ringed glyph, + read as * # or ¥, - as ~ or =, 1 as [ ] or | (and
# sometimes as [1), and 0 as @, O, o or Q, where Q often comes with a stray 0-like mark beside it. A lowercase o only counts
# as 0 in a signed number, since "To" often reads as "1o". A stray apostrophe between digits is dropped.
def clean_text(raw: str) -> str:
    text = raw.replace("®", "O").replace("©", "O")
    text = re.sub(r"\[1|\[(?=\d)", "1", text).replace("[", "")
    text = re.sub(r"(?<=[\d@|\]])[’'`](?=[\d@|\]])", "", text)
    tokens = []
    for token in text.split():
        token = re.sub(r"^[*+#¥]+[\]|]$", "+1", token)
        token = re.sub(r"^[*+#¥]+[\]|](?=1)", "+", token)
        token = re.sub(r"^[*+#¥]+", "+", token)
        token = re.sub(r"^[~=]+-?(?=[\d@|\]]|$)", "-", token)
        numeric = NUMBER_TOKEN.fullmatch(token) and (re.search(r"[\d@Q]", token) or token[0] in "+-")
        if numeric and ("o" not in token or token[0] in "+-"):
            token = re.sub(r"0?Q0?", "0", token.translate(DIGIT_MISREADS))
        else:
            token = token.replace("&", "O").replace("@", "O")
        tokens.append(token.capitalize())
    return " ".join(tokens)


def _border_mask(frame: np.ndarray) -> np.ndarray:
    pixels = frame.astype(int)
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    return (np.abs(red - green) <= 3) & (np.abs(green - blue) <= 4) & (green >= 60) & (green <= 75)


def _run_extent(row: np.ndarray, x: int) -> tuple[int, int]:
    left = x
    while left > 0 and row[left - 1]:
        left -= 1
    right = x
    while right < len(row) - 1 and row[right + 1]:
        right += 1
    return left, right


def _ocr_lines(tooltip: np.ndarray) -> list[tuple[str, tuple[int, int, int, int]]]:
    brightness = Image.fromarray(tooltip.max(axis=2).astype(np.uint8))
    image = ImageOps.invert(brightness.resize((brightness.width * OCR_SCALE, brightness.height * OCR_SCALE), Image.Resampling.LANCZOS))
    png = io.BytesIO()
    image.save(png, format="PNG")
    tsv = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "6", "tsv"], input=png.getvalue(), capture_output=True, check=True).stdout.decode()
    lines: dict[tuple[str, str, str], tuple[list[str], list[int]]] = {}
    for word in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if word["level"] != "5" or not word["text"].strip():
            continue
        left, top, width, height = (int(word[key]) // OCR_SCALE for key in ("left", "top", "width", "height"))
        words, bounds = lines.setdefault((word["block_num"], word["par_num"], word["line_num"]), ([], [left, top, left + width, top + height]))
        words.append(word["text"])
        bounds[:] = [min(bounds[0], left), min(bounds[1], top), max(bounds[2], left + width), max(bounds[3], top + height)]
    return [(" ".join(words), (bounds[0], bounds[1], bounds[2], bounds[3])) for words, bounds in lines.values()]


# The palette colour nearest the line's brightest pixels; the translucent background never reaches text brightness.
def _text_color(line: np.ndarray) -> str:
    pixels = line.reshape(-1, 3).astype(int)
    brightness = pixels.max(axis=1)
    text = pixels[brightness >= np.percentile(brightness, 90)].mean(axis=0)
    return min(TEXT_COLORS, key=lambda name: float(np.abs(np.array(TEXT_COLORS[name]) - text).sum()))
