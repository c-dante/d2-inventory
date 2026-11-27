import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from d2_inventory.corrections import apply_corrections, load_corrections, tooltip_key
from d2_inventory.modifiers import skeleton

ITEM_FIELDS = ("page", "item", "name", "base", "quality", "recipes", "modifiers")
FINGERPRINT_LENGTH = 12


# Every distinct item across all scans, newest scan first. The same stats in different scans are the same item, matched
# copy for copy, since identical items (two equal charms) are only told apart by being scanned together.
def load_inventory(captures_dir: Path) -> list[dict]:
    copies: dict[str, list[dict]] = {}
    for session in sorted(_scans(captures_dir), key=lambda scan: max(item["scanned"] for item in scan), reverse=True):
        seen: Counter[str] = Counter()
        for item in session:
            fingerprint = item["fingerprint"]
            index = seen[fingerprint]
            seen[fingerprint] += 1
            known = copies.setdefault(fingerprint, [])
            if index < len(known):
                known[index]["first_scanned"] = item["scanned"]
                known[index]["scans"] += 1
            else:
                known.append(item | {"first_scanned": item["scanned"], "scans": 1})
    return sorted((item for items in copies.values() for item in items), key=lambda item: item["scanned"], reverse=True)


# A stable hash of what makes an item itself: quality, identity (its table name, else the OCR'd name and base) and every
# modifier with its values. Wording is compared by skeleton so OCR doubling a letter between scans doesn't split an item.
def fingerprint(capture: dict) -> str:
    identity = capture.get("recipes") or [skeleton(capture.get("name") or ""), skeleton(capture.get("base") or "")]
    modifiers = [[mod["modifier"] or skeleton(mod["line"]), mod["values"]] for mod in capture.get("modifiers") or []]
    stats = json.dumps([capture.get("quality"), identity, modifiers], sort_keys=True)
    return hashlib.sha1(stats.encode()).hexdigest()[:FINGERPRINT_LENGTH]


# Processed captures grouped by session, each stamped with when its frame was captured.
def _scans(captures_dir: Path) -> list[list[dict]]:
    corrections = load_corrections(captures_dir)
    sessions = []
    for session_dir in sorted(path for path in captures_dir.iterdir() if path.is_dir()):
        items = []
        for path in sorted(session_dir.glob("*.json")):
            capture = json.loads(path.read_text())
            frame = path.with_suffix(".png")
            if "quality" not in capture or not frame.exists():
                continue
            key = tooltip_key(capture)
            capture = apply_corrections(capture, corrections.get(key, {}))
            tooltip = capture.get("tooltip") or {}
            items.append({
                "session": session_dir.name,
                "id": path.stem,
                "crop": f"{session_dir.name}/{tooltip['crop']}" if tooltip.get("crop") else None,
                "scanned": datetime.fromtimestamp(frame.stat().st_mtime).isoformat(timespec="seconds"),
                "fingerprint": fingerprint(capture),
                "tooltip_key": key,
            } | {field: capture.get(field) for field in ITEM_FIELDS})
        if items:
            sessions.append(items)
    return sessions
