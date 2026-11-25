from dataclasses import dataclass

import numpy as np

from d2_inventory.game_window import Point
from d2_inventory.layout import GRIDS, Box, Grid

TINT_THRESHOLD = 0.35
MIN_TINT_GREEN = 6
RING_INSET = 3
RING_WIDTH = 4
MAX_ITEM_WIDTH = 2
MAX_ITEM_HEIGHT = 4


@dataclass(frozen=True)
class HoveredItem:
    grid: str
    column: int
    row: int
    width: int
    height: int


# The cells that could belong to an item under the pointer, and the pixel box covering them.
@dataclass(frozen=True)
class Reach:
    grid: Grid
    column: int
    row: int
    columns: range
    rows: range

    @property
    def box(self) -> Box:
        first = self.grid.cell_box(self.columns[0], self.rows[0])
        last = self.grid.cell_box(self.columns[-1], self.rows[-1])
        return Box(first.left, first.top, last.right, last.bottom)


def reach_at(pointer: Point) -> Reach | None:
    for grid in GRIDS:
        cell = grid.cell_at(pointer)
        if cell is None:
            continue
        column, row = cell
        columns = range(max(0, column - MAX_ITEM_WIDTH + 1), min(grid.columns, column + MAX_ITEM_WIDTH))
        rows = range(max(0, row - MAX_ITEM_HEIGHT + 1), min(grid.rows, row + MAX_ITEM_HEIGHT))
        return Reach(grid, column, row, columns, rows)
    return None


# The hovered item: the bounding box of tinted cells in reach, if it covers the pointer's cell.
# Item art can hide the tint in a large item's middle cells, so the box bridges untinted cells.
def hovered_item(pixels: np.ndarray, reach: Reach) -> HoveredItem | None:
    origin = reach.box
    tinted = []
    for column in reach.columns:
        for row in reach.rows:
            box = reach.grid.cell_box(column, row)
            cell = pixels[box.top - origin.top : box.bottom - origin.top, box.left - origin.left : box.right - origin.left]
            if tint_score(cell) >= TINT_THRESHOLD:
                tinted.append((column, row))
    if not tinted:
        return None
    left, right = min(c for c, _ in tinted), max(c for c, _ in tinted)
    top, bottom = min(r for _, r in tinted), max(r for _, r in tinted)
    if not (left <= reach.column <= right and top <= reach.row <= bottom):
        return None
    return HoveredItem(reach.grid.name, left, top, right - left + 1, bottom - top + 1)


# Fraction of green-tinted pixels in a ring just inside the cell frame, where item art rarely reaches.
def tint_score(cell: np.ndarray) -> float:
    inner = cell[RING_INSET:-RING_INSET, RING_INSET:-RING_INSET].astype(int)
    ring = np.zeros(inner.shape[:2], dtype=bool)
    ring[:RING_WIDTH, :] = ring[-RING_WIDTH:, :] = ring[:, :RING_WIDTH] = ring[:, -RING_WIDTH:] = True
    red, green, blue = inner[ring].T
    return float(((green >= red * 1.3) & (green >= blue * 1.8) & (green >= MIN_TINT_GREEN)).mean())
