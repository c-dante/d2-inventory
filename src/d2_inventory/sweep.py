import logging
import queue
import signal
import subprocess
import threading
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from d2_inventory.game_window import GameWindow, Point
from d2_inventory.hover import HoveredItem, hovered_item, reach_at
from d2_inventory.layout import STASH, Box
from d2_inventory.page import PageTracker
from d2_inventory.process import SESSION_FILE, process_capture, write_json

POLL_SECONDS = 0.03
REPORT_SECONDS = 10.0
NEW_ITEM_SOUND = "/usr/share/sounds/freedesktop/stereo/bell.oga"
DUPLICATE_SOUND = "/usr/share/sounds/freedesktop/stereo/message.oga"
DUPLICATE_VOLUME = 0.25

log = logging.getLogger("d2_inventory.sweep")


@dataclass(frozen=True)
class Capture:
    frame: np.ndarray
    page: str
    item: HoveredItem
    pointer: Point


@dataclass
class Metrics:
    started: float = field(default_factory=time.monotonic)
    duplicates: int = 0
    unknown_page_skips: int = 0
    check_seconds: list[float] = field(default_factory=list)
    frame_seconds: list[float] = field(default_factory=list)
    captures_by_page: Counter[str] = field(default_factory=Counter)

    def summary(self, queued: int, ocr_seconds: list[float]) -> str:
        return (
            f"{sum(self.captures_by_page.values())} captured, {self.duplicates} duplicates, "
            f"{self.unknown_page_skips} skipped for unknown page, {len(self.check_seconds)} checks at {_millis(self.check_seconds)}, "
            f"full grabs at {_millis(self.frame_seconds)}, {len(ocr_seconds)} page OCRs at {_millis(ocr_seconds)}, "
            f"{queued} queued to write, {time.monotonic() - self.started:.0f}s elapsed"
        )


def _millis(seconds: list[float]) -> str:
    if not seconds:
        return "-"
    millis = 1000 * np.array(seconds)
    return f"{millis.mean():.1f} ms avg / {millis.max():.1f} ms max"


# Capture each newly hovered item into session_dir until interrupted, keyed by (page, column, row). SIGINT is re-armed
# because a sweep started from a background job (as serve's scan button does) inherits it ignored.
def sweep(window: GameWindow, session_dir: Path, character: str = "") -> None:
    signal.signal(signal.SIGINT, signal.default_int_handler)
    session_dir.mkdir(parents=True, exist_ok=False)
    write_json(session_dir / SESSION_FILE, {"character": character})
    _log_to(session_dir / "sweep.log")
    pending: queue.Queue[Capture | None] = queue.Queue()
    writer = threading.Thread(target=_write_captures, args=(pending, session_dir))
    writer.start()

    def grab_box(box: Box) -> np.ndarray:
        return window.grab(box.left, box.top, box.right - box.left, box.bottom - box.top)

    metrics = Metrics()
    seen: set[tuple[str, int, int]] = set()
    pages = PageTracker()
    candidate: HoveredItem | None = None
    handled: HoveredItem | None = None
    last_report = time.monotonic()
    log.info("session %s started; hover items, Ctrl+C to stop", session_dir)
    try:
        while True:
            time.sleep(POLL_SECONDS)
            if time.monotonic() - last_report >= REPORT_SECONDS:
                log.info(metrics.summary(pending.qsize(), pages.ocr_seconds))
                last_report = time.monotonic()

            if pages.observe(grab_box):
                log.info("page is now %s", pages.page)

            pointer = window.pointer()
            reach = reach_at(pointer) if pointer is not None else None
            if pointer is None or reach is None:
                candidate = handled = None
                continue
            started = time.monotonic()
            item = hovered_item(grab_box(reach.box), reach)
            metrics.check_seconds.append(time.monotonic() - started)
            if item is None:
                candidate = handled = None
                continue
            if item == handled:
                continue
            if item != candidate:
                candidate = item
                continue
            handled, candidate = item, None

            page = pages.page if item.grid == STASH.name else item.grid
            if page is None:
                metrics.unknown_page_skips += 1
                log.warning("skipped %s: no page read yet; move the pointer off the stash once so the page label and tabs are visible", item)
                continue
            started = time.monotonic()
            frame = window.grab()
            metrics.frame_seconds.append(time.monotonic() - started)
            key = (page, item.column, item.row)
            if key in seen:
                metrics.duplicates += 1
                _play(DUPLICATE_SOUND, DUPLICATE_VOLUME)
                continue
            seen.add(key)
            metrics.captures_by_page[page] += 1
            pending.put(Capture(frame, page, item, pointer))
            _play(NEW_ITEM_SOUND, 1.0)
            log.info("captured %s (%s, %s) %dx%d", page, item.column, item.row, item.width, item.height)
    except KeyboardInterrupt:
        log.info("stopping, %d captures left to write", pending.qsize())
    finally:
        pending.put(None)
        writer.join()
        log.info("final: %s", metrics.summary(0, pages.ocr_seconds))
        log.info("captures by page: %s", dict(sorted(metrics.captures_by_page.items())))


def _play(sound: str, volume: float) -> None:
    subprocess.Popen(["pw-play", f"--volume={volume}", sound], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _log_to(log_file: Path) -> None:
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    for handler in (logging.StreamHandler(), logging.FileHandler(log_file)):
        handler.setFormatter(formatter)
        log.addHandler(handler)
    log.setLevel(logging.INFO)


# Save each capture, then OCR it right away so its item shows up while the sweep is still running.
def _write_captures(pending: "queue.Queue[Capture | None]", session_dir: Path) -> None:
    while (capture := pending.get()) is not None:
        stem = f"{capture.page}-{capture.item.column}-{capture.item.row}"
        Image.fromarray(capture.frame).save(session_dir / f"{stem}.png", compress_level=1)
        metadata_path = session_dir / f"{stem}.json"
        write_json(metadata_path, {"page": capture.page, "item": asdict(capture.item), "pointer": asdict(capture.pointer)})
        try:
            details = process_capture(metadata_path, capture.frame)
        except Exception:
            log.exception("could not read %s; `d2-inventory process %s` retries it", stem, session_dir)
            continue
        if details["tooltip"] is None:
            log.warning("read %s: no tooltip found", stem)
            continue
        flagged = sum(mod["modifier"] is None or mod.get("in_range") is False for mod in details["modifiers"])
        log.info("read %s: %s %s%s", stem, details["quality"], details["name"], f", {flagged} flagged" if flagged else "")
