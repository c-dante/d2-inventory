import hashlib
import json
from pathlib import Path

from d2_inventory.process import item_details
from d2_inventory.tooltip import TooltipLine

CORRECTIONS_FILE = "corrections.json"
TOOLTIP_KEY_LENGTH = 12


# Hand fixes for misread tooltip lines, per item: the item's raw OCR output, then each raw line mapped to what it really
# says. Keying by item keeps a fix to one item's +115 off another item's real +15, and keying by raw OCR keeps fixes valid
# when cleaning or matching improves.
def load_corrections(captures_dir: Path) -> dict[str, dict[str, str]]:
    path = captures_dir / CORRECTIONS_FILE
    return json.loads(path.read_text()) if path.exists() else {}


# Record that a raw OCR'd line of an item reads as text; an empty text forgets the correction.
def save_correction(captures_dir: Path, item: str, raw: str, text: str) -> None:
    if not item or not raw:
        raise ValueError("correction needs the item's tooltip key and the raw OCR'd line it replaces")
    corrections = load_corrections(captures_dir)
    fixes = corrections.setdefault(item, {})
    text = text.strip()
    if text:
        fixes[raw] = text
    else:
        fixes.pop(raw, None)
    if not fixes:
        del corrections[item]
    (captures_dir / CORRECTIONS_FILE).write_text(json.dumps(corrections, indent=2, sort_keys=True))


# Identifies an item scan by exactly what Tesseract read, which a rescan misread the same way reproduces.
def tooltip_key(capture: dict) -> str:
    raw = "\n".join(line["raw"] for line in (capture.get("tooltip") or {}).get("lines", []))
    return hashlib.sha1(raw.encode()).hexdigest()[:TOOLTIP_KEY_LENGTH]


# Re-derive a capture's name, base and modifiers from its tooltip with corrected lines swapped in. Every line with a fix
# is verified, since someone checked it against the item, even a value outside the known range; a fix that changed the
# text also keeps what OCR read.
def apply_corrections(capture: dict, fixes: dict[str, str]) -> dict:
    lines = [TooltipLine(**line) for line in (capture.get("tooltip") or {}).get("lines", [])]
    if not any(line.raw in fixes for line in lines):
        return capture
    originals = {line.raw: line.text for line in lines}
    fixed = capture | item_details([TooltipLine(fixes.get(line.raw, line.text), line.raw, line.color) for line in lines])
    for mod in fixed["modifiers"]:
        if mod["raw"] in fixes:
            mod["verified"] = True
            if fixes[mod["raw"]] != originals[mod["raw"]]:
                mod["ocr_line"] = originals[mod["raw"]]
    return fixed
