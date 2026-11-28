import json
import os
import re
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
from PIL import Image

from d2_inventory.gamedata import game_data
from d2_inventory.layout import grid_named
from d2_inventory.modifiers import item_pools, match_line
from d2_inventory.names import identify
from d2_inventory.tooltip import TooltipLine, clean_text, find_tooltip, read_tooltip

SESSION_FILE = "session.json"
MODIFIER_COLOR = "blue"
RUNE_QUOTES = ("'", '"')
ATTACK_SPEED_LINE = re.compile(r"\bclass\b.*\battack speed$", re.IGNORECASE)
NAME_COLOR_QUALITY = {
    "gold": "unique",
    "green": "set",
    "yellow": "rare",
    "blue": "magic",
    "orange": "crafted",
    "white": "normal",
    "gray": "normal",
}


# Add tooltip text, name, base, quality and properties to every capture's JSON in a sweep session. Rematching reuses each
# capture's stored OCR output, re-cleaning and re-matching it without running Tesseract again.
def process_session(session_dir: Path, rematch: bool = False) -> None:
    captures = capture_paths(session_dir)
    if not captures:
        raise SystemExit(f"No capture JSON files in {session_dir}; pass a folder under captures/ written by `d2-inventory sweep`.")
    started = time.monotonic()
    missing = 0
    for index, metadata_path in enumerate(captures, start=1):
        if rematch:
            rematch_capture(metadata_path)
            continue
        metadata = process_capture(metadata_path)
        if metadata["tooltip"] is None:
            missing += 1
            print(f"[{index}/{len(captures)}] {metadata_path.stem}: no tooltip found")
        else:
            print(f"[{index}/{len(captures)}] {metadata_path.stem}: {metadata['quality']} {metadata['name']!r} {metadata['base'] or ''}")
    if rematch:
        print(f"rematched {len(captures)} captures in {time.monotonic() - started:.0f}s")
        return
    print(f"processed {len(captures)} captures in {time.monotonic() - started:.0f}s, {missing} without a tooltip")


# A session's capture JSON files, without its session settings.
def capture_paths(session_dir: Path) -> list[Path]:
    return sorted(path for path in session_dir.glob("*.json") if path.name != SESSION_FILE)


# OCR one capture's tooltip and save its text, name, base, quality and modifiers into its JSON; frame skips re-reading the
# screenshot when the caller still has it.
def process_capture(metadata_path: Path, frame: np.ndarray | None = None) -> dict:
    metadata = json.loads(metadata_path.read_text())
    if frame is None:
        frame = np.asarray(Image.open(metadata_path.with_suffix(".png")).convert("RGB"))
    item = metadata["item"]
    span = grid_named(item["grid"]).span_box(item["column"], item["row"], item["width"], item["height"])
    box = find_tooltip(frame, (span.left + span.right) // 2)
    if box is None:
        metadata["tooltip"] = None
    else:
        lines = read_tooltip(frame, box)
        crop_name = f"{metadata_path.stem}.tooltip.png"
        Image.fromarray(frame[box.top : box.bottom + 1, box.left : box.right + 1]).save(metadata_path.parent / crop_name)
        metadata["tooltip"] = {"box": asdict(box), "crop": crop_name, "lines": [asdict(line) for line in lines]}
        metadata.update(item_details(lines))
    write_json(metadata_path, metadata)
    return metadata


def rematch_capture(metadata_path: Path) -> None:
    metadata = json.loads(metadata_path.read_text())
    if not metadata.get("tooltip"):
        return
    lines = [TooltipLine(clean_text(line["raw"]), line["raw"], line["color"]) for line in metadata["tooltip"]["lines"]]
    metadata["tooltip"]["lines"] = [asdict(line) for line in lines]
    metadata.update(item_details(lines))
    write_json(metadata_path, metadata)


# Write JSON through a temporary file so a reader polling the session never sees half a file.
def write_json(path: Path, data: dict) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(data, indent=2))
    os.replace(temporary, path)


# Name and quality come from the first line's colour; unique, set, rare and crafted items put the base on a second line
# in the same colour, runewords on a gray second line under a gold name.
def item_details(lines: list[TooltipLine]) -> dict:
    if not lines:
        return {"name": None, "base": None, "quality": None, "properties": []}
    name = lines[0]
    quality = NAME_COLOR_QUALITY.get(name.color, "unknown")
    has_base = len(lines) > 1 and (lines[1].color == name.color or (name.color == "gold" and lines[1].color == "gray"))
    runes = has_base and lines[1].raw.lstrip().startswith(RUNE_QUOTES)
    if has_base and name.color == "gold" and (lines[1].color == "gray" or runes):
        quality = "runeword"
    base = lines[1].text if has_base and not runes else None
    property_lines = lines[2 if has_base else 1 :]
    data = game_data()
    identity = identify(data, quality, name.text, base)
    pools = item_pools(data, identity.recipes, identity.crafted)
    return {
        "name": identity.name,
        "base": identity.base,
        "ocr_name": name.text,
        "ocr_base": base,
        "quality": quality,
        "properties": [line.text for line in property_lines],
        "recipes": sorted({recipe.name for recipe in identity.recipes}),
        "modifiers": [
            match_line(line.text, pools) | {"raw": line.raw}
            for line in property_lines
            if line.color == MODIFIER_COLOR and not ATTACK_SPEED_LINE.search(line.text)
        ],
    }
