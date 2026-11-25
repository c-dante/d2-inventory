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


STASH = Grid("stash", left=216, top=285, columns=10, rows=10)
INVENTORY = Grid("inventory", left=1692, top=737, columns=10, rows=4)
GRIDS = (STASH, INVENTORY)
PAGE_WIDGET = Box(415, 948, 675, 1002)
PAGE_LABEL = Box(470, 955, 630, 995)
PERSONAL_TAB = Box(219, 240, 335, 272)
SHARED_TAB = Box(349, 240, 465, 272)
