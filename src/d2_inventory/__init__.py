import argparse
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw

from d2_inventory.game_window import GameWindow
from d2_inventory.hover import TINT_THRESHOLD, hovered_item, reach_at, tint_score
from d2_inventory.inventory import SESSION_FORMAT
from d2_inventory.layout import GRIDS, PAGE_LABEL, SCREEN_HEIGHT, SCREEN_WIDTH
from d2_inventory.page import PageTracker
from d2_inventory.process import process_session
from d2_inventory.sweep import sweep
from d2_inventory.web import serve, serve_with_reload

ASPECT_TOLERANCE = 3


def main() -> None:
    parser = argparse.ArgumentParser(prog="d2-inventory")
    commands = parser.add_subparsers(dest="command", required=True)
    snap_parser = commands.add_parser("snap", help="save one frame with the grid layout drawn over it")
    snap_parser.add_argument("output", type=Path, nargs="?", default=Path("snap.png"))
    sweep_parser = commands.add_parser("sweep", help="capture every item you hover into captures/<session>/")
    sweep_parser.add_argument("--session", default=datetime.now().strftime(SESSION_FORMAT), help="session label (default: start time)")
    sweep_parser.add_argument("--captures-dir", type=Path, default=Path("captures"))
    sweep_parser.add_argument("--character", default="", help="whose personal stash and inventory this sweep covers")
    process_parser = commands.add_parser("process", help="OCR the tooltips of a sweep session into its capture JSON")
    process_parser.add_argument("session_dir", type=Path, help="e.g. captures/20261124-190630")
    process_parser.add_argument("--rematch", action="store_true", help="re-clean and re-match the stored OCR text without running Tesseract")
    serve_parser = commands.add_parser("serve", help="browse processed captures in a table at http://127.0.0.1:<port>/")
    serve_parser.add_argument("captures_dir", type=Path, nargs="?", default=Path("captures"))
    serve_parser.add_argument("--port", type=int, default=8000)
    serve_parser.add_argument("--no-reload", dest="reload", action="store_false", help="don't restart the server when the source changes")
    args = parser.parse_args()

    if args.command == "process":
        process_session(args.session_dir, args.rematch)
        return
    if args.command == "serve":
        (serve_with_reload if args.reload else serve)(args.captures_dir, args.port)
        return
    window = open_game_window()
    if args.command == "snap":
        snap(window, args.output)
    else:
        sweep(window, args.captures_dir / args.session, args.character)


def open_game_window() -> GameWindow:
    window = GameWindow(SCREEN_HEIGHT)
    if abs(window.width - SCREEN_WIDTH) > ASPECT_TOLERANCE:
        raise SystemExit(
            f"D2R is {window.pixel_width}x{window.pixel_height}; the layout needs a 16:9 window such as 1920x1080, 2560x1440 or "
            "3840x2160. Set one in D2R's video options."
        )
    return window


# Save a frame with every cell's tint score and the page label region drawn on, to check the layout against the live game.
def snap(window: GameWindow, output: Path) -> None:
    pointer = window.pointer()
    frame = window.grab()
    image = Image.fromarray(frame)
    draw = ImageDraw.Draw(image)
    for grid in GRIDS:
        for column in range(grid.columns):
            for row in range(grid.rows):
                box = grid.cell_box(column, row)
                score = tint_score(frame[box.top : box.bottom, box.left : box.right])
                draw.rectangle((box.left, box.top, box.right - 1, box.bottom - 1), outline="lime" if score >= TINT_THRESHOLD else "red")
                draw.text((box.left + 3, box.top + 2), f"{score:.2f}", fill="white")
    draw.rectangle((PAGE_LABEL.left, PAGE_LABEL.top, PAGE_LABEL.right, PAGE_LABEL.bottom), outline="cyan")
    image.save(output)
    reach = reach_at(pointer) if pointer is not None else None
    item = None
    if reach is not None:
        box = reach.box
        item = hovered_item(frame[box.top : box.bottom, box.left : box.right], reach)
    pages = PageTracker()
    for _ in range(2):
        pages.observe(lambda box: frame[box.top : box.bottom, box.left : box.right])
    print(f"page {pages.page or 'unreadable'}, pointer {pointer}, hovered {item}, saved {output}")
