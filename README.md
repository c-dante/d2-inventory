# d2-inventory

Catalogue Diablo II: Resurrected stash items by hovering over them. A sweep watches the game window, captures each item's tooltip as you mouse over it, and `process` OCRs the tooltips into JSON.

## Requirements

- Linux with D2R running under XWayland (Wine/Proton), at 2560x1440
- [uv](https://docs.astral.sh/uv/), `tesseract`, and `pw-play` (PipeWire) for the capture chimes

## Usage

```sh
uv run d2-inventory snap                      # save one frame with the stash grid drawn on, to check the layout
uv run d2-inventory sweep                     # hover items; captures go to captures/<start time>/, Ctrl+C to stop
uv run d2-inventory process captures/<session>  # OCR each capture's tooltip into its JSON and match its modifiers
uv run d2-inventory process captures/<session> --rematch  # re-clean and re-match the stored OCR text, no Tesseract
uv run d2-inventory serve                     # browse the inventory in a table at http://127.0.0.1:8000/, restarting on code changes (--no-reload to stop that)
```

`serve` merges every processed session into one inventory. Each item is fingerprinted by its quality, identity and modifier values. An item seen in several scans shows its most recent scan, with its first scan date and scan count. Identical items scanned together, such as two equal charms, count as separate copies.

Click a modifier line in the table to fix a misread. Corrections are saved to `captures/corrections.json` per item, keyed by the item's raw OCR output, so fixing one item's `+15` to `+115` leaves another item's real `+15` alone. A rescan that misreads the item exactly the same way gets the same fix when the inventory loads, and the item is matched and fingerprinted again. Fixes survive `--rematch`. The original captures are never changed. Corrected lines show a ✎ mark. Clearing the text restores the OCR reading. A line that is right as read, even outside its known range, can be confirmed with the ✓ button shown on hover; it stops being flagged and shows a ✓ mark. Saving a fix with unchanged text does the same.

`process` matches each blue property line to the game's own wording and the range its numbers can roll in. For example, `138% Extra Gold Ffrem Monsters` on Gheed's Fortune becomes `X% Extra Gold from Monsters`, `[138]`, range `[80, 160]`. Lines are matched first against the item's own table, found by its name: uniques, set items, runewords with their runes' bonuses, or a magic item's prefix and suffix. Next comes every affix tier, then any stat's wording. Crafted items also check the fixed bonuses of every cube recipe their base could have been crafted by: a crafted amulet's FCR is checked against the Caster Amulet's 5–10%. Weapon class and attack speed lines are base info, not modifiers, and are skipped. Tesseract confuses the D2 font's 0s and 1s, so a value outside its known range is repaired if possible. The repair inserts a dropped 1, deletes a stray 0, or swaps a 0 and a 1, up to two edits. It is kept only when exactly one cheapest variant fits the range, and every tier of the modifier agrees on it. A value already in range in some tier is never touched. Repaired values keep the OCR reading in `ocr_values` and show a ≈ mark in the table. `in_range: false` means no unambiguous repair exists, either because a digit was misread in some other way or because the line was matched to the wrong recipe. This step needs the game data below.

## Game data

Item property ranges and stat wording come from the game's own tables. Extract them from your install (nothing is downloaded, and `gamedata/` is git-ignored):

```sh
uv run scripts/extract_gamedata.py "/path/to/Diablo II Resurrected"
```

Pass the folder containing `D2R.exe` and `Data/`. The script runs in its own Python 3.10 environment because its CASC reader, PyCASC, needs older packages. Re-run it after game patches; `gamedata/build.json` records the version it came from.
