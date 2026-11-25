from dataclasses import dataclass

from d2_inventory.game_window import Point

SCREEN_WIDTH = 2560
SCREEN_HEIGHT = 1440
CELL_PITCH = 65.4


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True)
class Grid:
    name: str
    left: int
    top: int
    columns: int
    rows: int

    def cell_at(self, point: Point) -> tuple[int, int] | None:
        column = int((point.x - self.left) // CELL_PITCH)
        row = int((point.y - self.top) // CELL_PITCH)
        if not (0 <= column < self.columns and 0 <= row < self.rows):
            return None
        return column, row

    def cell_box(self, column: int, row: int) -> Box:
        return Box(
            round(self.left + column * CELL_PITCH),
            round(self.top + row * CELL_PITCH),
            round(self.left + (column + 1) * CELL_PITCH),
            round(self.top + (row + 1) * CELL_PITCH),
        )

    def span_box(self, column: int, row: int, width: int, height: int) -> Box:
        first = self.cell_box(column, row)
        last = self.cell_box(column + width - 1, row + height - 1)
        return Box(first.left, first.top, last.right, last.bottom)


STASH = Grid("stash", left=216, top=285, columns=10, rows=10)
INVENTORY = Grid("inventory", left=1692, top=737, columns=10, rows=4)
GRIDS = (STASH, INVENTORY)


def grid_named(name: str) -> Grid:
    for grid in GRIDS:
        if grid.name == name:
            return grid
    raise ValueError(f"Unknown grid {name!r}; expected one of {[grid.name for grid in GRIDS]}.")
PAGE_WIDGET = Box(415, 948, 675, 1002)
PAGE_LABEL = Box(470, 955, 630, 995)
PERSONAL_TAB = Box(219, 240, 335, 272)
SHARED_TAB = Box(349, 240, 465, 272)
