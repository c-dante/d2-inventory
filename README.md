# d2-inventory

Catalogue Diablo II: Resurrected stash items by hovering over them. A sweep watches the game window, captures each item's tooltip as you mouse over it, and `process` OCRs the tooltips into JSON.

## Requirements

- Linux with D2R running under XWayland (Wine/Proton), at 2560x1440
- [uv](https://docs.astral.sh/uv/), `tesseract`, and `pw-play` (PipeWire) for the capture chimes

## Usage

```sh
uv run d2-inventory snap                      # save one frame with the stash grid drawn on, to check the layout
uv run d2-inventory sweep                     # hover items; captures go to captures/<start time>/, Ctrl+C to stop
uv run d2-inventory process captures/<session>  # OCR each capture's tooltip into its JSON
```

## Game data

Item property ranges and stat wording come from the game's own tables. Extract them from your install (nothing is downloaded, and `gamedata/` is git-ignored):

```sh
uv run scripts/extract_gamedata.py "/path/to/Diablo II Resurrected"
```

Pass the folder containing `D2R.exe` and `Data/`. The script runs in its own Python 3.10 environment because its CASC reader, PyCASC, needs older packages. Re-run it after game patches; `gamedata/build.json` records the version it came from.
