# /// script
# requires-python = "==3.10.*"
# dependencies = ["PyCASC==0.1.0"]
# ///
# Extract the D2R item tables and item strings from a local install's CASC storage into gamedata/.
# PyCASC pins packages that only work on Python 3.10, so this runs in its own environment: `uv run scripts/extract_gamedata.py`.
import argparse
import csv
import json
import sys
from pathlib import Path

import PyCASC

EXCEL = [
    "UniqueItems", "SetItems", "Sets", "Runes", "MagicPrefix", "MagicSuffix", "automagic", "Properties",
    "ItemStatCost", "armor", "weapons", "misc", "ItemTypes", "gems", "qualityitems", "skills", "skilldesc", "charstats", "RarePrefix", "RareSuffix", "cubemain",
]
STRINGS = ["item-gems", "item-modifiers", "item-nameaffixes", "item-names", "item-runes", "skills"]


# D2R's root file is a text list of "path|content key|...", which PyCASC has no parser for.
def parse_d2r_root(_uid, data, _reader):
    text = data.decode("utf-8") if isinstance(data, bytes) else data
    return [(PyCASC.NAMED_FILE, *line.split("|")[:2]) for line in text.splitlines() if "|" in line]


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract D2R item tables and strings from a local install into gamedata/.")
    parser.add_argument("install", type=Path, help="D2R install folder, the one containing D2R.exe and Data/")
    parser.add_argument("--output", type=Path, default=Path("gamedata"), help="output folder (default: gamedata)")
    args = parser.parse_args()
    if not (args.install / ".build.info").exists():
        sys.exit(f"{args.install} has no .build.info; pass the D2R install folder (the one containing D2R.exe and Data/).")

    PyCASC.parse_root_file = parse_d2r_root
    storage = PyCASC.DirCASCReader(str(args.install))
    content_keys = {name: key for _, name, key in storage.file_translate_table}
    wanted = {f"data:data/global/excel/{name}.txt": f"excel/{name.lower()}.txt" for name in EXCEL}
    wanted |= {f"data:data/local/lng/strings/{name}.json": f"strings/{name}.json" for name in STRINGS}

    for source, target in wanted.items():
        if source not in content_keys:
            sys.exit(f"{source} is not in this install's file list; the game layout changed, so update EXCEL/STRINGS in this script.")
        data = storage.get_file_by_ckey(content_keys[source])
        path = args.output / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"{target}: {len(data):,} bytes")

    with open(args.install / ".build.info", newline="") as build_info:
        rows = list(csv.reader(build_info, delimiter="|"))
    build = dict(zip((column.split("!")[0] for column in rows[0]), rows[1]))
    (args.output / "build.json").write_text(json.dumps({"version": build.get("Version"), "build_key": build.get("Build Key")}, indent=2))
    print(f"extracted {len(wanted)} files from D2R {build.get('Version')} into {args.output}/")


if __name__ == "__main__":
    main()
