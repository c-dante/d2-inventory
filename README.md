# d2-inventory

Catalogue Diablo II: Resurrected stash items by hovering over them. Each tooltip is captured, OCR'd, and matched against the game's own modifier ranges.

## Requirements

- Linux with D2R running under XWayland (Wine/Proton), in a 16:9 window (1920x1080, 2560x1440, 3840x2160…)
- [uv](https://docs.astral.sh/uv/), `tesseract`, and `pw-play` (PipeWire) for the capture chimes
- Game data extracted from your install (below)

## Usage

```sh
uv run d2-inventory serve   # web app at http://127.0.0.1:8000/
```

- **Scan:** set a character, press Start, hover items. Each item shows up as soon as it's read, so misreads can be fixed during the scan.
- **Inventory:** every scan merged into one table, with filters by quality, modifier, day or scan. Click a modifier line to fix a misread, or ✓ to confirm it's right.
- **Scans:** delete old scans, drop duplicates, or keep only the newest per character.

The same steps also work from the command line:

```sh
uv run d2-inventory snap                          # save a frame with the stash grid drawn on
uv run d2-inventory sweep --character <name>      # capture hovered items, Ctrl+C to stop
uv run d2-inventory process captures/<session>    # re-read a session's captures
uv run d2-inventory process captures/<session> --rematch  # re-match stored text, no OCR
```

See [docs/how-it-works.md](docs/how-it-works.md) for capture, OCR repair, hand fixes and scan management.

## Game data

```sh
uv run scripts/extract_gamedata.py "/path/to/Diablo II Resurrected"
```

Reads the game's tables from your install into `gamedata/` (git-ignored). Re-run after patches.

## AI use

This software was developed with the help of AI coding tools. A person directed the work and reviewed the changes, but parts of the code and docs were AI-generated. Review it before relying on it.

## Tip jar

If d2-inventory is useful to you, tips are welcome at this Coinbase Wallet address. It takes ETH, USDC and other
tokens on Ethereum, Base, Polygon, Arbitrum, Optimism or any other EVM network:

```
0x6632e4f98b5f9acecfd264ab21479c5e2d32e431
```

## Licence

MIT, plus a condition that the code may not be used to train AI models. See [LICENSE](LICENSE).
