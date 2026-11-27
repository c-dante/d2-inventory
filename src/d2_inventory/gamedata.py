import csv
import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

GAMEDATA_DIR = Path("gamedata")
EXTRACT_HINT = 'run `uv run scripts/extract_gamedata.py "/path/to/Diablo II Resurrected"` first'
UNIQUE_PROPERTIES = 12
SET_ITEM_PROPERTIES = 9
RUNEWORD_PROPERTIES = 7
RUNEWORD_RUNES = 6
SOCKET_SLOTS = ("weapon", "helm", "shield")
BASE_TABLES = ("armor", "weapons", "misc")
RARE_ITYPES = 7
RARE_ETYPES = 4
AFFIX_PROPERTIES = 3
PROPERTY_STATS = 7
BASE_FAMILY_COLUMNS = ("code", "normcode", "ubercode", "ultracode")
CRAFTED_OUTPUT = ",crf"
CUBE_MODS = 5
CUBE_RESULT = "->"


@dataclass(frozen=True)
class Property:
    code: str
    param: str
    min: int
    max: int


@dataclass(frozen=True)
class PropertyStat:
    func: int
    stat: str
    value: str


@dataclass(frozen=True)
class Skill:
    name: str
    class_only: str


@dataclass(frozen=True)
class RareName:
    name: str
    item_types: frozenset[str]
    excluded_types: frozenset[str]

    def fits(self, types: frozenset[str]) -> bool:
        return bool(self.item_types & types) and not self.excluded_types & types


# A named source of item properties: one unique, set item, runeword, or one tier of a magic affix.
@dataclass(frozen=True)
class Recipe:
    kind: str
    name: str
    properties: tuple[Property, ...]


class GameData:
    def __init__(self, root: Path = GAMEDATA_DIR):
        if not (root / "build.json").exists():
            raise SystemExit(f"No game data in {root}/; {EXTRACT_HINT}.")
        self.root = root
        self.strings: dict[str, str] = {}
        for path in sorted((root / "strings").glob("*.json")):
            for entry in json.loads(path.read_text(encoding="utf-8-sig")):
                self.strings[entry["Key"]] = entry["enUS"]
        self.stats = {row["Stat"]: row for row in self._table("itemstatcost")}
        self.property_stats = {row["code"]: _property_stats(row) for row in self._table("properties")}
        self.classes = [row for row in self._table("charstats") if row["StrClassOnly"]]
        self.skills = self._skills()
        self.uniques = self._recipes("unique", self._table("uniqueitems"), "index", "prop{}", "par{}", "min{}", "max{}", UNIQUE_PROPERTIES)
        self.set_items = self._recipes("set", self._table("setitems"), "index", "prop{}", "par{}", "min{}", "max{}", SET_ITEM_PROPERTIES)
        runewords = [row for row in self._table("runes") if row["complete"] == "1"]
        self.runewords = self._recipes("runeword", runewords, "Name", "T1Code{}", "T1Param{}", "T1Min{}", "T1Max{}", RUNEWORD_PROPERTIES)
        self.runeword_runes = {self.string(row["Name"]): [row[f"Rune{n}"] for n in range(1, RUNEWORD_RUNES + 1) if row[f"Rune{n}"]] for row in runewords}
        gems = self._table("gems")
        self.gem_names = {row["code"]: row["name"] for row in gems}
        self.socket_bonuses = {
            slot: self._recipes(f"{slot} socket", gems, "name", f"{slot}Mod{{}}Code", f"{slot}Mod{{}}Param", f"{slot}Mod{{}}Min", f"{slot}Mod{{}}Max", AFFIX_PROPERTIES)
            for slot in SOCKET_SLOTS
        }
        affix_columns = ("mod{}code", "mod{}param", "mod{}min", "mod{}max", AFFIX_PROPERTIES)
        self.prefixes = self._recipes("prefix", self._table("magicprefix"), "Name", *affix_columns)
        self.suffixes = self._recipes("suffix", self._table("magicsuffix"), "Name", *affix_columns)
        self.automagic = self._recipes("automagic", self._table("automagic"), "Name", *affix_columns)
        parents = {row["Code"]: [row["Equiv1"], row["Equiv2"]] for row in self._table("itemtypes") if row["Code"]}
        self.base_types = {
            self.string(row["namestr"]): _ancestors(parents, [row["type"], row.get("type2", "")])
            for table in BASE_TABLES
            for row in self._table(table)
            if row["namestr"]
        }
        self.base_families = {
            self.string(row["namestr"]): frozenset(row[column] for column in BASE_FAMILY_COLUMNS if row.get(column))
            for table in BASE_TABLES
            for row in self._table(table)
            if row["namestr"]
        }
        self.base_names = sorted(self.base_types)
        self.rare_prefixes = self._rare_names("rareprefix")
        self.rare_suffixes = self._rare_names("raresuffix")
        self.crafted = self._crafted()

    def string(self, key: str) -> str:
        return self.strings.get(key, key)

    # The crafting recipes a base could have gone into, matched on its item type or its normal/exceptional/elite codes.
    def crafted_recipes(self, base: str | None) -> list[Recipe]:
        codes = self.base_types.get(base or "", frozenset()) | self.base_families.get(base or "", frozenset())
        return [recipe for code, recipe in self.crafted if code in codes]

    # Cube recipes that make crafted items, keyed by the item type or base code of the magic item they take.
    def _crafted(self) -> list[tuple[str, Recipe]]:
        crafted = []
        for row in self._table("cubemain"):
            if row["enabled"] != "1" or CRAFTED_OUTPUT not in row["output"]:
                continue
            (recipe,) = self._recipes("crafted", [row], "description", "mod {}", "mod {} param", "mod {} min", "mod {} max", CUBE_MODS)[row["description"]]
            name = row["description"].split(CUBE_RESULT)[-1].strip()
            crafted.append((row["input 1"].strip('"').split(",")[0], Recipe(recipe.kind, name, recipe.properties)))
        return crafted

    # A runeword as it rolls in each kind of base: its own properties summed with its runes' weapon, helm or shield bonuses.
    def runeword_variants(self, runeword: Recipe) -> list[Recipe]:
        names = [self.gem_names[code] for code in self.runeword_runes.get(runeword.name, []) if code in self.gem_names]
        variants = []
        for bonuses in self.socket_bonuses.values():
            runes = [prop for name in names for recipe in bonuses.get(name, []) for prop in recipe.properties]
            variants.append(Recipe(runeword.kind, runeword.name, _summed(runeword.properties + tuple(runes))))
        return variants

    # Rare name words with the item types they can appear on (itype) and can't (etype).
    def _rare_names(self, table: str) -> list[RareName]:
        return [
            RareName(
                self.string(row["name"]),
                frozenset(row[f"itype{n}"] for n in range(1, RARE_ITYPES + 1) if row.get(f"itype{n}")),
                frozenset(row[f"etype{n}"] for n in range(1, RARE_ETYPES + 1) if row.get(f"etype{n}")),
            )
            for row in self._table(table)
        ]

    def _table(self, name: str) -> list[dict[str, str]]:
        path = self.root / "excel" / f"{name}.txt"
        if not path.exists():
            raise SystemExit(f"{path} is missing; {EXTRACT_HINT}.")
        with path.open(newline="", encoding="utf-8-sig") as table:
            return [row for row in csv.DictReader(table, delimiter="\t", quoting=csv.QUOTE_NONE) if any(row.values())]

    def _skills(self) -> dict[str, Skill]:
        names = {row["skilldesc"]: self.string(row["str name"]) for row in self._table("skilldesc")}
        class_only = {row["class"][:3].lower(): self.string(row["StrClassOnly"]) for row in self.classes}
        skills = {}
        for row in self._table("skills"):
            skill = Skill(names.get(row["skilldesc"], row["skill"]), class_only.get(row["charclass"], ""))
            skills[row["skill"].lower()] = skill
            skills[row["*Id"]] = skill
        return skills

    def _recipes(self, kind: str, rows: list[dict[str, str]], name_column: str, code: str, param: str, low: str, high: str, count: int) -> dict[str, list[Recipe]]:
        recipes: dict[str, list[Recipe]] = {}
        for row in rows:
            if not row.get(name_column):
                continue
            properties = tuple(
                Property(row[code.format(n)], row[param.format(n)], as_int(row[low.format(n)]), as_int(row[high.format(n)]))
                for n in range(1, count + 1)
                if row.get(code.format(n))
            )
            name = self.string(row[name_column])
            recipes.setdefault(name, []).append(Recipe(kind, name, properties))
        return recipes


@cache
def game_data() -> GameData:
    return GameData()


def _property_stats(row: dict[str, str]) -> tuple[PropertyStat, ...]:
    return tuple(
        PropertyStat(as_int(row[f"func{n}"]), row[f"stat{n}"], row[f"val{n}"])
        for n in range(1, PROPERTY_STATS + 1)
        if row[f"func{n}"]
    )


def _ancestors(parents: dict[str, list[str]], types: list[str]) -> frozenset[str]:
    found: set[str] = set()
    pending = [code for code in types if code]
    while pending:
        code = pending.pop()
        if code not in found:
            found.add(code)
            pending += [parent for parent in parents.get(code, []) if parent]
    return frozenset(found)


def _summed(properties: tuple[Property, ...]) -> tuple[Property, ...]:
    totals: dict[tuple[str, str], Property] = {}
    for prop in properties:
        total = totals.get((prop.code, prop.param))
        totals[(prop.code, prop.param)] = Property(prop.code, prop.param, total.min + prop.min, total.max + prop.max) if total else prop
    return tuple(totals.values())


def as_int(text: str) -> int:
    return int(text) if text.strip().lstrip("-").isdigit() else 0
