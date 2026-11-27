import difflib
import re
from dataclasses import dataclass
from functools import cache

from d2_inventory.gamedata import GameData, Property, Recipe, as_int

PLACEHOLDER = "X"
MIN_LINE_SCORE = 0.7
POISON_FRAMES_PER_SECOND = 25
POISON_DAMAGE_SCALE = 256
PERLEVEL_LEVELS = (1, 99)
CLASS_SKILL_RANGE = (1, 3)
SOCKET_RANGE = (1, 6)
ITEM_LEVEL_SCALED = (1, 255)
FORMAT_FIELD = re.compile(r"%(\+?)d|%0|%s|%1|%%|%i")
TEXT_FIELDS = ("%s", "%1")
OCR_NUMBER = re.compile(r"[+\-]?\d+(?:[-/]\d+)?")
OCR_NUMBER_PUNCTUATION = "%:,.()"
SKELETON_NUMBER = re.compile(r"[+\-]?\b(?:X|\d+)\b")
DAMAGE_STRINGS = {
    "mindamage": ("maxdamage", "strModMinDamage", "strModMinDamageRange"),
    "firemindam": ("firemaxdam", "strModFireDamage", "strModFireDamageRange"),
    "lightmindam": ("lightmaxdam", "strModLightningDamage", "strModLightningDamageRange"),
    "magicmindam": ("magicmaxdam", "strModMagicDamage", "strModMagicDamageRange"),
    "coldmindam": ("coldmaxdam", "strModColdDamage", "strModColdDamageRange"),
    "poisonmindam": ("poisonmaxdam", "strModPoisonDamage", "strModPoisonDamageRange"),
}
FUNC_STRINGS = {5: "ModStr1g", 6: "ModStr1f", 7: "strModEnhancedDamage", 20: "ModStre9s", 23: "strethereal"}
ITEM_FLAGS = {"Socketable": SOCKET_RANGE, "ModStre9s": None, "strethereal": None}
ANY_STAT = "any stat"
REPAIR_TICKS = 100
REPAIR_SLOW_STRING = "ModStre9u"
MAX_REPAIR_EDITS = 2
REPAIR_INSERTS = {"1": 1.0, "0": 1.5}
REPAIR_DELETES = {"0": 1.0, "1": 1.5}
REPAIR_SWAPS = {"0": ("1", 1.2), "1": ("0", 1.5)}

type Field = tuple[int, int] | str


# One tooltip line an item can roll: its wording with X for each number, and each number's possible range.
@dataclass(frozen=True)
class Modifier:
    template: str
    ranges: tuple[tuple[int, int], ...]
    source: str
    stat: str


# The modifiers an item can carry, most specific first: its own recipes (runewords with their runes' bonuses), then every
# affix tier and class skill alongside any crafting recipe's bonuses, then every stat's wording without ranges.
def item_pools(data: GameData, recipes: list[Recipe], crafted: list[Recipe] | None = None) -> list[list[Modifier]]:
    recipes = [variant for recipe in recipes for variant in (data.runeword_variants(recipe) if recipe.kind == "runeword" else [recipe])]
    crafted_modifiers = [modifier for recipe in crafted or [] for modifier in recipe_modifiers(data, recipe)]
    pools = [affix_modifiers(data) + crafted_modifiers, stat_modifiers(data)]
    if recipes:
        pools.insert(0, [modifier for recipe in recipes for modifier in recipe_modifiers(data, recipe)])
    return pools


# Match one OCR'd tooltip line to the most similar modifier in the first pool that has one, preferring a modifier
# whose ranges hold the line's numbers when several share the wording.
def match_line(text: str, pools: list[list[Modifier]]) -> dict:
    values = _ocr_numbers(text)
    line = skeleton(text)
    for pool in pools:
        by_skeleton: dict[str, list[Modifier]] = {}
        for candidate in pool:
            by_skeleton.setdefault(skeleton(candidate.template), []).append(candidate)
        score, key = max(((difflib.SequenceMatcher(None, line, key).ratio(), key) for key in by_skeleton), default=(0.0, ""))
        if score < MIN_LINE_SCORE:
            continue
        candidates = by_skeleton[key]
        as_read = [candidate for candidate in candidates if _in_range(_fit(values, candidate.ranges), candidate.ranges) is True]
        repaired = [candidate for candidate in candidates if _in_range(_reading(values, candidate), candidate.ranges) is True]
        unambiguous = len({tuple(_reading(values, candidate)) for candidate in repaired}) == 1
        best = (as_read or (repaired if unambiguous else []) or candidates)[0]
        known = best.source != ANY_STAT
        if not known:
            fitted = values
        elif not as_read and unambiguous:
            fitted = _signed(_reading(values, best), best.ranges)
        else:
            fitted = _signed(_fit(values, best.ranges), best.ranges)
        match = {
            "line": text,
            "modifier": best.template,
            "values": fitted,
            "ranges": [list(bounds) for bounds in best.ranges] if known else None,
            "in_range": _in_range(fitted, best.ranges) if known else None,
            "source": best.source,
            "score": round(score, 2),
        }
        if known and fitted != _fit(values, best.ranges):
            match["ocr_values"] = _fit(values, best.ranges)
        return match
    return {"line": text, "modifier": None, "values": values}


# The modifiers one recipe (unique, set item, runeword, affix tier) puts on an item.
def recipe_modifiers(data: GameData, recipe: Recipe) -> list[Modifier]:
    modifiers = [modifier for prop in recipe.properties for modifier in property_modifiers(data, prop, recipe.name)]
    return modifiers + _group_modifiers(data, modifiers, recipe.name)


def property_modifiers(data: GameData, prop: Property, source: str) -> list[Modifier]:
    stats = data.property_stats.get(prop.code, ())
    damages = [stat.stat for stat in stats if stat.func == 15 and stat.stat in DAMAGE_STRINGS]
    if damages:
        return [_damage_modifier(data, damage, prop, source) for damage in damages]
    funcs = {stat.func for stat in stats}
    for func, key in FUNC_STRINGS.items():
        if func in funcs:
            return [_modifier(data.string(key), [_range(prop.min, prop.max)], source, prop.code)]
    modifiers = []
    for stat in stats:
        param = stat.value if stat.func == 21 else prop.param
        modifier = _stat_modifier(data, stat.stat, param, prop.min, prop.max, source)
        if modifier:
            modifiers.append(modifier)
    groups = {data.stats[stat.stat]["dgrp"] for stat in stats if stat.stat in data.stats}
    if len(modifiers) > 1 and len(groups) == 1 and "" not in groups:
        row = data.stats[stats[0].stat]
        return [_modifier(data.string(row["dgrpstrpos"]), [_range(prop.min, prop.max)], source, prop.code)]
    return modifiers


# Every tier of every magic, rare and automagic affix, plus the class skills wands, staves and other class items roll.
@cache
def affix_modifiers(data: GameData) -> list[Modifier]:
    tables = (data.prefixes, data.suffixes, data.automagic)
    modifiers = [modifier for table in tables for tiers in table.values() for recipe in tiers for modifier in recipe_modifiers(data, recipe)]
    class_skills = {skill for skill in data.skills.values() if skill.class_only}
    modifiers += [Modifier(f"+X to {skill.name} {skill.class_only}", (CLASS_SKILL_RANGE,), "class skill", "item_singleskill") for skill in class_skills]
    return modifiers


# Every stat's wording with unknown ranges, plus the socket, ethereal and indestructible flags.
@cache
def stat_modifiers(data: GameData) -> list[Modifier]:
    modifiers = [modifier for stat in data.stats if (modifier := _stat_modifier(data, stat, "", 0, 0, ANY_STAT))]
    flags = [_modifier(data.string(key), [bounds] if bounds else [], "item flag", key) for key, bounds in ITEM_FLAGS.items()]
    return modifiers + flags


# Compare text by letters only: numbers and X become #, punctuation drops, and doubled letters (an OCR habit) collapse.
def skeleton(text: str) -> str:
    text = SKELETON_NUMBER.sub("#", text).lower()
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z#]", "", text))


# Chance-to-cast stores the chance in min and the skill level in max; charges store the charge count in min and the
# level in max, negative when they scale with item level.
def _stat_modifier(data: GameData, stat: str, param: str, minimum: int, maximum: int, source: str) -> Modifier | None:
    row = data.stats.get(stat)
    if not row or not row["descfunc"]:
        return None
    func = int(row["descfunc"])
    text = data.string(row["descstrneg"] if maximum < 0 and row["descstrneg"] else row["descstrpos"])
    rolled = _range(minimum, maximum)
    if row["op base"] == "level" and row["op param"]:
        per_level = as_int(param) or maximum
        rolled = _range(*((per_level * level) >> int(row["op param"]) for level in PERLEVEL_LEVELS))
    skill = data.skills.get(param.lower()) if param else None
    skill_name = skill.name if skill else param
    fields: list[Field] = [rolled]
    if func == 13:
        text = data.string(data.classes[as_int(param)]["StrAllSkills"])
    elif func == 14:
        tab = as_int(param)
        character = data.classes[tab // 3]
        text = f"{data.string(character[f'StrSkillTab{tab % 3 + 1}'])} {data.string(character['StrClassOnly'])}"
    elif func == 11:
        speed = as_int(param) or maximum
        if 0 < speed < REPAIR_TICKS:
            text = data.string(REPAIR_SLOW_STRING)
            fields = [(1, 1), _range(REPAIR_TICKS // speed, REPAIR_TICKS // speed)]
    elif func == 15:
        fields = [(minimum, minimum), (maximum, maximum), skill_name]
    elif func == 24:
        level, charges = (ITEM_LEVEL_SCALED if value < 0 else (value, value) for value in (maximum, minimum))
        fields = [level, skill_name, (0, charges[1]), charges]
    elif func in (16, 28):
        fields.append(skill_name)
    elif func == 27:
        fields += [skill_name, skill.class_only if skill else ""]
    if row["descstr2"]:
        text = f"{text} {data.string(row['descstr2'])}"
    return _modifier(text, fields, source, stat)


def _damage_modifier(data: GameData, stat: str, prop: Property, source: str) -> Modifier:
    _, single, ranged = DAMAGE_STRINGS[stat]
    low, high = prop.min, prop.max
    fields: list[Field] = [(low, low), (high, high)]
    if stat == "poisonmindam":
        frames = as_int(prop.param)
        low, high = (round(value * frames / POISON_DAMAGE_SCALE) for value in (prop.min, prop.max))
        seconds = frames // POISON_FRAMES_PER_SECOND
        fields = [(low, low), (high, high), (seconds, seconds)]
    if low == high:
        fields.pop(0)
    return _modifier(data.string(single if low == high else ranged), fields, source, stat)


# Recipes that roll each stat of a display group separately still show one line when the rolls allow it: the four
# resistances or attributes as "All ..." when equal, and separate minimum and maximum damage as "Adds X-X".
def _group_modifiers(data: GameData, modifiers: list[Modifier], source: str) -> list[Modifier]:
    single = {modifier.stat: modifier for modifier in modifiers if len(modifier.ranges) == 1}
    grouped = []
    for minimum, (maximum, _, ranged) in DAMAGE_STRINGS.items():
        if minimum in single and maximum in single:
            grouped.append(_modifier(data.string(ranged), [single[minimum].ranges[0], single[maximum].ranges[0]], source, minimum))
    for group in {row["dgrp"] for row in data.stats.values() if row["dgrp"]}:
        members = [row for row in data.stats.values() if row["dgrp"] == group]
        if not all(row["Stat"] in single for row in members):
            continue
        low = max(single[row["Stat"]].ranges[0][0] for row in members)
        high = min(single[row["Stat"]].ranges[0][1] for row in members)
        if low <= high:
            grouped.append(_modifier(data.string(members[0]["dgrpstrpos"]), [(low, high)], source, f"dgrp{group}"))
    return grouped


# Fill a printf-style game string: numbers become X with their range, %s takes the next text field.
def _modifier(text: str, fields: list[Field], source: str, stat: str) -> Modifier:
    ranges: list[tuple[int, int]] = []
    remaining = iter(fields)
    last_range = (0, 0)

    def fill(match: re.Match) -> str:
        nonlocal last_range
        spec = match.group(0)
        if spec == "%%":
            return "%"
        field = next(remaining, "" if spec in TEXT_FIELDS else last_range)
        if isinstance(field, str):
            return field
        last_range = field
        ranges.append(field)
        return f"+{PLACEHOLDER}" if match.group(1) and field[0] >= 0 else PLACEHOLDER

    template = re.sub(r"\s+", " ", FORMAT_FIELD.sub(fill, text)).strip()
    return Modifier(template, tuple(ranges), source, stat)


def _range(first: int, second: int) -> tuple[int, int]:
    return (min(first, second), max(first, second))


def _ocr_numbers(text: str) -> list[int]:
    values = []
    for token in text.split():
        token = token.strip(OCR_NUMBER_PUNCTUATION)
        if OCR_NUMBER.fullmatch(token):
            first, *rest = re.split(r"(?<=\d)[-/]", token)
            values += [int(first), *(int(part) for part in rest)]
    return values


# OCR often drops the dash in "Adds 1-74": when a line is one number short, split a number where the halves fit.
def _fit(values: list[int], ranges: tuple[tuple[int, int], ...]) -> list[int]:
    if len(values) + 1 != len(ranges):
        return values
    for index, value in enumerate(values):
        digits = str(abs(value))
        for cut in range(1, len(digits)):
            split = values[:index] + [int(digits[:cut]), int(digits[cut:])] + values[index + 1 :]
            if _in_range(split, ranges):
                return split
    return values


# The line's numbers as they fit the modifier: a dropped dash restored, and each out-of-range value repaired if it can be.
def _reading(values: list[int], modifier: Modifier) -> list[int]:
    if modifier.source == ANY_STAT:
        return values
    fitted = _fit(values, modifier.ranges)
    if _in_range(fitted, modifier.ranges) is not False:
        return fitted
    return [value if low <= _bounded(value, low, high) <= high else _repair(value, low, high) for value, (low, high) in zip(fitted, modifier.ranges)]


# The D2 font's 0 and 1 are what Tesseract gets wrong: a thin 1 drops out, a 1 or a % sprouts a stray 0, and one is read as
# the other. Undo the cheapest such misread that lands the value in its known range, and only when no other equally cheap
# one does too; a value it can't place stays as read and flagged.
def _repair(value: int, low: int, high: int) -> int:
    sign = -1 if value < 0 else 1
    found: dict[int, float] = {}
    pending = [(str(abs(value)), 0.0, 0)]
    while pending:
        digits, cost, edits = pending.pop()
        if edits and digits and _bounded(sign * int(digits), low, high) in range(low, high + 1):
            candidate = sign * int(digits)
            found[candidate] = min(cost, found.get(candidate, cost))
        if edits == MAX_REPAIR_EDITS:
            continue
        for position in range(len(digits) + 1):
            for digit, extra in REPAIR_INSERTS.items():
                pending.append((digits[:position] + digit + digits[position:], cost + extra, edits + 1))
            if position < len(digits):
                current = digits[position]
                if current in REPAIR_DELETES:
                    pending.append((digits[:position] + digits[position + 1 :], cost + REPAIR_DELETES[current], edits + 1))
                if current in REPAIR_SWAPS:
                    pending.append((digits[:position] + REPAIR_SWAPS[current][0] + digits[position + 1 :], cost + REPAIR_SWAPS[current][1], edits + 1))
    if not found:
        return value
    cheapest = min(found.values())
    winners = [candidate for candidate, cost in found.items() if cost == cheapest]
    return winners[0] if len(winners) == 1 else value


# OCR reads + as -; a stat that can't be negative takes its value unsigned, so a misread sign doesn't split an item.
def _signed(values: list[int], ranges: tuple[tuple[int, int], ...]) -> list[int]:
    return [abs(value) if index < len(ranges) and ranges[index][0] >= 0 else value for index, value in enumerate(values)]


# A value as its range holds it: the tooltip drops the sign of a negative stat it words as "increased by", and OCR drops signs.
def _bounded(value: int, low: int, high: int) -> int:
    if low >= 0:
        return abs(value)
    return -abs(value) if high <= 0 else value


def _in_range(values: list[int], ranges: tuple[tuple[int, int], ...]) -> bool | None:
    if len(values) != len(ranges):
        return None
    return all(low <= _bounded(value, low, high) <= high for value, (low, high) in zip(values, ranges))
