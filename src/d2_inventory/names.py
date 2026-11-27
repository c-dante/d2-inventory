import difflib
from dataclasses import dataclass, field
from functools import cache

from d2_inventory.gamedata import GameData, Recipe
from d2_inventory.modifiers import skeleton

MIN_NAMED_SCORE = 0.8
MIN_PART_SCORE = 0.6
MAX_AFFIX_WORDS = 3
NAMED_QUALITIES = ("unique", "set", "runeword")
RARE_QUALITIES = ("rare", "crafted")


# An item's name and base as the game spells them, and the recipes that give it its modifiers.
@dataclass(frozen=True)
class Identity:
    name: str | None
    base: str | None
    recipes: list[Recipe] = field(default_factory=list)
    crafted: list[Recipe] = field(default_factory=list)


# Map OCR'd name and base lines onto the game's tables. Uniques, sets and runewords are one table name (looked up in each
# other's tables too, since a misread colour picks the wrong one); magic names are prefix + base + suffix; rare and crafted
# names are two words from the rare name tables, and crafted items also carry the recipes their base could have been
# crafted by. Parts that match nothing keep their OCR'd text.
def identify(data: GameData, quality: str | None, name: str | None, base: str | None) -> Identity:
    canonical_base = _best(_index(data, "base"), base, MIN_PART_SCORE)
    base = canonical_base[0] if canonical_base else base
    if not name:
        return Identity(name, base)
    if quality in NAMED_QUALITIES:
        kinds = [quality] + [kind for kind in NAMED_QUALITIES if kind != quality]
        for kind in kinds:
            match = _best(_index(data, kind), name, MIN_NAMED_SCORE)
            if match:
                return Identity(match[0], base, list(_named_tables(data)[kind][match[0]]))
        return Identity(name, base)
    if quality == "magic":
        return _magic(data, name.split()) or Identity(name, base)
    if quality in RARE_QUALITIES:
        crafted = data.crafted_recipes(base) if quality == "crafted" else []
        return Identity(_rare(data, name.split(), base) or name, base, crafted=crafted)
    return Identity(name, base)


# Try every split of the words into optional prefix, required base and optional suffix; keep the best-matching split.
def _magic(data: GameData, words: list[str]) -> Identity | None:
    best: tuple[float, Identity] | None = None
    for start in range(min(MAX_AFFIX_WORDS, len(words) - 1) + 1):
        for end in range(start + 1, len(words) + 1):
            if len(words) - end > MAX_AFFIX_WORDS:
                continue
            parts = [(words[:start], "prefix"), (words[start:end], "base"), (words[end:], "suffix")]
            matches = []
            for part, kind in parts:
                if part:
                    match = _best(_index(data, kind), " ".join(part), MIN_PART_SCORE)
                    if not match:
                        break
                    matches.append((kind, match, len(skeleton(" ".join(part)))))
            else:
                score = sum(ratio * length for _, (_, ratio), length in matches) / sum(length for *_, length in matches)
                found = {kind: canonical for kind, (canonical, _), _ in matches}
                recipes = data.prefixes.get(found.get("prefix", ""), []) + data.suffixes.get(found.get("suffix", ""), [])
                identity = Identity(" ".join(found[kind] for kind in ("prefix", "base", "suffix") if kind in found), found["base"], recipes)
                if best is None or score > best[0]:
                    best = (score, identity)
    return best[1] if best else None


# Rare and crafted names are a prefix and suffix word, each limited to the item types it can appear on.
def _rare(data: GameData, words: list[str], base: str | None) -> str | None:
    if len(words) != 2:
        return None
    types = data.base_types.get(base or "")
    matches = []
    for word, names in zip(words, (data.rare_prefixes, data.rare_suffixes)):
        index = {skeleton(rare.name): rare.name for rare in names if types is None or rare.fits(types)}
        match = _best(index, word, MIN_PART_SCORE)
        if not match:
            return None
        matches.append(match[0])
    return " ".join(matches)


def _best(index: dict[str, str], text: str | None, cutoff: float) -> tuple[str, float] | None:
    if not text:
        return None
    key = skeleton(text)
    match = difflib.get_close_matches(key, index, n=1, cutoff=cutoff)
    return (index[match[0]], difflib.SequenceMatcher(None, key, match[0]).ratio()) if match else None


def _named_tables(data: GameData) -> dict[str, dict[str, list[Recipe]]]:
    return {"unique": data.uniques, "set": data.set_items, "runeword": data.runewords}


# Each name table keyed by skeleton, for fuzzy lookup of OCR'd text.
@cache
def _index(data: GameData, kind: str) -> dict[str, str]:
    names = {
        "base": data.base_names,
        "prefix": list(data.prefixes),
        "suffix": list(data.suffixes),
    }.get(kind) or list(_named_tables(data)[kind])
    return {skeleton(name): name for name in names}
