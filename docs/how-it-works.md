# How it works

## Capture

A sweep polls the D2R window over XWayland. It only reads the screen: it never reads game memory or sends input.

- **Layout:** stash and inventory grids, the page widget and the stash tabs are measured at 2560x1440 (`layout.py`). Any 16:9 window is scaled to that size when it's read, so pointer positions and grabs always use layout coordinates. Other aspect ratios are refused, because D2R places its panels differently there.
- **Hover:** D2R tints the cells under a hovered item green. The item is the bounding box of the tinted cells around the pointer.
- **Page:** the pager label ("Page 2 / 5") is OCR'd only when the widget matches a clean reference image. Otherwise a lit personal tab means the personal stash.
- **Captures:** each hovered item is saved as a frame and a JSON file in `captures/<start time>/`, then read straight away.

## Reading

`process` OCRs the tooltip and matches each blue property line to the game's own wording and roll range. For example, `138% Extra Gold Ffrem Monsters` on Gheed's Fortune becomes `X% Extra Gold from Monsters`, value 138, range 80–160.

- **Matching order:** the item's own table comes first, found by its name: a unique, set item, runeword with its runes, or a magic item's affixes. Then every affix tier, then any stat's wording.
- **Crafted items:** these are also checked against the fixed bonuses of every cube recipe their base could come from.
- **Skipped lines:** weapon class and attack speed lines are base info, not modifiers.
- **0/1 repair:** Tesseract confuses the D2 font's 0s and 1s. A value outside its range is repaired by up to two edits: insert a 1, delete a 0, or swap a 0 and a 1. The repair is kept only when exactly one cheapest variant fits, and every tier agrees on it. A value that fits some tier as read is never touched. The OCR reading is kept in `ocr_values`.
- **`in_range: false`:** no unambiguous repair was found.

## Hand fixes

Fixes are saved in `captures/corrections.json`, keyed by the item's raw OCR text and then the line. Fixing one item's `+15` therefore never changes another item's real `+15`.

- **Rescans:** a rescan that misreads an item the same way gets the same fix.
- **`--rematch`:** fixes survive it.
- **Captures:** the original captures are never changed.
- **Confirming:** a confirmed line (✓) is marked verified and is no longer flagged, even if it's outside its range.

## Inventory

`serve` merges every scan into one inventory, fingerprinting each item by its quality, identity and modifier values.

- **Several scans:** an item seen in several scans shows its newest one, with its first scan date and scan count.
- **Identical items:** identical items scanned together, such as two equal charms, count as separate copies.
- **Characters:** a scan's character is stored in its `session.json`. It applies to personal stash and inventory items, never the shared stash.

## Scans

The browser starts the sweep as a subprocess and stops it with SIGINT, as Ctrl+C would. Scan state lives in `captures/scan.json`, so a running sweep survives `serve` restarting.

On the Scans page, **Remove duplicates** deletes scans whose items, copy for copy, are all in some newer scan, so the inventory loses nothing. **Keep newest per character** deletes every other scan; scans with no character count as one group. Deleted scans are gone for good, but hand fixes are kept.

## Game data

`scripts/extract_gamedata.py` reads the game's tables from your install through CASC into `gamedata/`, which is git-ignored. It runs in its own Python 3.10 environment, because PyCASC needs older packages. `gamedata/build.json` records the game version.
