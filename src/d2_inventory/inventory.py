import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from d2_inventory.corrections import apply_corrections, load_corrections, tooltip_key
from d2_inventory.modifiers import skeleton
from d2_inventory.process import SESSION_FILE, capture_paths, write_json

ITEM_FIELDS = ("page", "item", "name", "base", "quality", "recipes", "modifiers")
FINGERPRINT_LENGTH = 12
SHARED_PAGE = "shared-"
SESSION_FORMAT = "%Y%m%d-%H%M%S"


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
                known[index]["sessions"].append(item["session"])
            else:
                known.append(item | {"first_scanned": item["scanned"], "scans": 1, "sessions": [item["session"]]})
    return sorted((item for items in copies.values() for item in items), key=lambda item: item["scanned"], reverse=True)


# Every session folder, newest first, with its character, item counts and how many copies of each fingerprint it holds,
# so the scans page can tell which scans hold items no other scan has.
def list_scans(captures_dir: Path) -> list[dict]:
    corrections = load_corrections(captures_dir)
    scans = []
    for session_dir in sorted((path for path in captures_dir.iterdir() if path.is_dir()), reverse=True):
        items = _session_items(session_dir, corrections)
        scans.append({
            "name": session_dir.name,
            "started": _session_start(session_dir.name),
            "character": session_settings(session_dir).get("character") or None,
            "captures": len(capture_paths(session_dir)),
            "items": len(items),
            "flagged": sum(any(_flagged(mod) for mod in item["modifiers"] or []) for item in items),
            "fingerprints": Counter(item["fingerprint"] for item in items),
        })
    return scans


def _session_start(name: str) -> str | None:
    try:
        return datetime.strptime(name, SESSION_FORMAT).isoformat(timespec="seconds")
    except ValueError:
        return None


def _flagged(mod: dict) -> bool:
    return not mod.get("verified") and (mod["modifier"] is None or mod.get("in_range") is False)


# A stable hash of what makes an item itself: quality, identity (its table name, else the OCR'd name and base) and every
# modifier with its values. Wording is compared by skeleton so OCR doubling a letter between scans doesn't split an item.
def fingerprint(capture: dict) -> str:
    identity = capture.get("recipes") or [skeleton(capture.get("name") or ""), skeleton(capture.get("base") or "")]
    modifiers = [[mod["modifier"] or skeleton(mod["line"]), mod["values"]] for mod in capture.get("modifiers") or []]
    stats = json.dumps([capture.get("quality"), identity, modifiers], sort_keys=True)
    return hashlib.sha1(stats.encode()).hexdigest()[:FINGERPRINT_LENGTH]


# One session's processed items, newest capture first, as the scan page reviews them.
def load_session(captures_dir: Path, session: str) -> list[dict]:
    session_dir = captures_dir / session
    if not session_dir.is_dir():
        return []
    items = _session_items(session_dir, load_corrections(captures_dir))
    return sorted(items, key=lambda item: item["scanned"], reverse=True)


# A session's settings: whose personal stash and inventory it covers.
def session_settings(session_dir: Path) -> dict:
    path = session_dir / SESSION_FILE
    return json.loads(path.read_text()) if path.exists() else {}


def save_session_settings(session_dir: Path, settings: dict) -> None:
    write_json(session_dir / SESSION_FILE, session_settings(session_dir) | settings)


# Every character named by a session, for the scan page to offer.
def known_characters(captures_dir: Path) -> list[str]:
    names = {session_settings(path).get("character") for path in captures_dir.iterdir() if path.is_dir()}
    return sorted(name for name in names if name)


# Processed captures grouped by session.
def _scans(captures_dir: Path) -> list[list[dict]]:
    corrections = load_corrections(captures_dir)
    sessions = [_session_items(path, corrections) for path in sorted(captures_dir.iterdir()) if path.is_dir()]
    return [items for items in sessions if items]


# A session's processed captures with hand fixes applied, each stamped with when its frame was captured, the character
# the scan was for and, off the shared stash, whose character it belongs to.
def _session_items(session_dir: Path, corrections: dict[str, dict[str, str]]) -> list[dict]:
    character = session_settings(session_dir).get("character") or None
    items = []
    for path in capture_paths(session_dir):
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
            "scan_character": character,
            "character": None if str(capture.get("page", "")).startswith(SHARED_PAGE) else character,
        } | {field: capture.get(field) for field in ITEM_FIELDS})
    return items
