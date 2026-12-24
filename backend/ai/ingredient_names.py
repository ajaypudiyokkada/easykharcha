"""One place that decides what an ingredient is called and when two names mean the same item.

- `split_note("Onion, sliced")` -> ("Onion", "sliced"): prep notes never live in a stock item's name.
- `match_key(name)` is the comparison key: case, plurals, text in brackets or after a comma and a
  small alias list of common Indian kitchen names all collapse to one key, so "Refined flour (maida)",
  "All-purpose flour" and "Maida" are one item.
- `display_name(name)` is the plain name a NEW stock item is created with.

Used by the setup suggestion (ai/recipe_composer.py, ai/ek_setup.py), by apply (ai/ek_apply.py) and
by the one-off duplicate merge command (stock/management/commands/merge_duplicate_stock.py)."""

import re

_WHITESPACE = re.compile(r"\s+")
_BRACKETED = re.compile(r"\s*[(\[][^()\[\]]*[)\]]\s*")
_TRAILING_FOR = re.compile(r"\s+(?:for|to make|used for|used in)\s+.*$", re.IGNORECASE)
NOTE_MAX_LENGTH = 120

# (display name, [every spelling that means the same item]). The display name is what a new item is
# called; every spelling (and the display name itself) matches an existing item of any of them.
ALIAS_GROUPS: list[tuple[str, list[str]]] = [
    (
        "Maida",
        [
            "maida",
            "flour",
            "refined flour",
            "all purpose flour",
            "all-purpose flour",
            "plain flour",
        ],
    ),
    ("Corn flour", ["corn flour", "cornflour", "corn starch", "cornstarch"]),
    ("Ice", ["ice", "ice cube", "ice cubes"]),
    ("Black pepper", ["black pepper", "black pepper powder", "pepper powder"]),
    ("Chilli powder", ["chilli powder", "red chilli powder", "chili powder", "red chili powder"]),
    ("Bread crumbs", ["bread crumbs", "breadcrumbs", "bread crumb"]),
    ("Mayonnaise", ["mayonnaise", "mayo"]),
    ("Curd", ["curd", "yogurt", "yoghurt", "dahi"]),
    ("Coriander", ["coriander", "cilantro", "dhania", "coriander leaves", "fresh coriander"]),
    ("Capsicum", ["capsicum", "bell pepper", "green capsicum", "green bell pepper"]),
    (
        "Cooking oil",
        ["cooking oil", "oil", "refined oil", "vegetable oil", "sunflower oil", "oil for frying"],
    ),
    ("Cumin seeds", ["cumin seeds", "cumin", "jeera"]),
    ("Paratha", ["paratha", "roll wrap"]),
    ("Potato", ["potato", "aloo"]),
    ("Onion", ["onion", "pyaz"]),
    ("Tomato", ["tomato", "tamatar"]),
    ("Spring onion", ["spring onion", "green onion", "scallion"]),
    ("Chicken", ["chicken", "boneless chicken"]),
]


def _plain(text: str) -> str:
    return _WHITESPACE.sub(" ", str(text or "").strip().lower())


def _singular_word(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 4 and word.endswith(("oes", "ches", "shes", "xes")):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
        word = word[:-1]
    # chilli / chilly / chili all land on the same spelling
    if word == "chili":
        word = "chilli"
    if word.endswith("y") and len(word) > 3:
        word = word[:-1] + "i"
    return word


def _base_key(plain_name: str) -> str:
    words = [_singular_word(w) for w in _plain(plain_name).replace("-", " ").split()]
    return " ".join(words)


def _alias_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for display, spellings in ALIAS_GROUPS:
        group_key = _base_key(display)
        for spelling in [display, *spellings]:
            index[_base_key(spelling)] = group_key
    return index


_ALIAS_INDEX = _alias_index()
_ALIAS_DISPLAY = {_base_key(display): display for display, _ in ALIAS_GROUPS}


def split_note(name) -> tuple[str, str]:
    """Plain ingredient name + the prep note that was written into it."""
    text = " ".join(str(name or "").split())
    notes: list[str] = []
    for match in re.finditer(r"[(\[]([^()\[\]]*)[)\]]", text):
        inner = match.group(1).strip()
        if inner:
            notes.append(inner)
    text = _BRACKETED.sub(" ", text).strip()
    if "," in text:
        text, _, tail = text.partition(",")
        if tail.strip():
            notes.append(tail.strip())
    match = _TRAILING_FOR.search(text)
    if match:
        notes.append(match.group(0).strip())
        text = text[: match.start()]
    plain = " ".join(text.split()) or " ".join(str(name or "").split())
    plain_key = match_key(plain)
    kept = [n for n in notes if match_key(n) != plain_key]
    note = "; ".join(kept)
    return plain, note[:NOTE_MAX_LENGTH].strip()


def name_words(name) -> set[str]:
    """The singular words of a name with its notes dropped: {"hakka", "noodle"} for "Hakka Noodles"."""
    return set(_base_key(split_note_plain(name)[0]).split())


def is_clean_name(name) -> bool:
    """True when the name has no prep words, brackets or "for ..." text in it."""
    return split_note_plain(name)[0] == " ".join(str(name or "").split())


def match_key(name) -> str:
    """Same key for case, plural, bracket/comma-text and alias differences."""
    plain, _note = split_note_plain(name)
    key = _base_key(plain)
    return _ALIAS_INDEX.get(key, key)


def split_note_plain(name) -> tuple[str, str]:
    """split_note without the alias-note filter (avoids a loop through match_key)."""
    text = " ".join(str(name or "").split())
    text = _BRACKETED.sub(" ", text).strip()
    text = text.partition(",")[0]
    text = _TRAILING_FOR.sub("", text)
    return " ".join(text.split()) or " ".join(str(name or "").split()), ""


def display_name(name) -> str:
    """The plain name a new stock item gets: no note, and the alias group's own name when it has one."""
    plain, _note = split_note(name)
    key = _base_key(plain)
    group_key = _ALIAS_INDEX.get(key)
    if group_key is not None and group_key in _ALIAS_DISPLAY:
        return _ALIAS_DISPLAY[group_key]
    return plain[:1].upper() + plain[1:] if plain else plain
