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
uv run d2-inventory serve                     # browse the inventory in a table at http://127.0.0.1:8000/
```

`serve` merges every processed session into one inventory. Each item is fingerprinted by its quality, identity and modifier values. An item seen in several scans shows its most recent scan, with its first scan date and scan count. Identical items scanned together, such as two equal charms, count as separate copies.

`process` matches each blue property line to the game's own wording and the range its numbers can roll in. For example, `138% Extra Gold Ffrem Monsters` on Gheed's Fortune becomes `X% Extra Gold from Monsters`, `[138]`, range `[80, 160]`. Lines are matched first against the item's own table, found by its name: uniques, set items, runewords with their runes' bonuses, or a magic item's prefix and suffix. Next comes every affix tier, then any stat's wording. `in_range: false` usually means OCR misread a digit. This step needs the game data below.

## Game data

Item property ranges and stat wording come from the game's own tables. Extract them from your install (nothing is downloaded, and `gamedata/` is git-ignored):

```sh
uv run scripts/extract_gamedata.py "/path/to/Diablo II Resurrected"
```

Pass the folder containing `D2R.exe` and `Data/`. The script runs in its own Python 3.10 environment because its CASC reader, PyCASC, needs older packages. Re-run it after game patches; `gamedata/build.json` records the version it came from.
