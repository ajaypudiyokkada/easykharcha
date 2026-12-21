"""Brand names on a count sheet are copied as written. The model may fix an obvious spelling ("Sauch" ->
"Sauce", "Fast up" -> "Fast&Up") but it must never swap one brand for another ("Fast up" -> "7UP").
`trusted_english` is the server's guard for the model's English reading of a Latin-script name: when a
known brand is in either name, both must carry the same brand, otherwise the reading is dropped and the
name as written is used."""

from invoices.normalize import normalize_name

# canonical key -> the spellings that mean it, normalised (lower case, "&" -> "and", no punctuation).
BRANDS: dict[str, tuple[str, ...]] = {
    "fastup": ("fast up", "fast and up", "fastup", "fast n up"),
    "pulpy": ("pulpy",),
    "coke": ("coca cola", "cocacola", "coke"),
    "sprite": ("sprite",),
    "fanta": ("fanta",),
    "thumsup": ("thums up", "thumbs up", "thumsup"),
    "bisleri": ("bisleri",),
    "amul": ("amul",),
    "creative": ("creative",),
    "7up": ("7up", "7 up", "seven up"),
    "pepsi": ("pepsi",),
    "limca": ("limca",),
    "maaza": ("maaza",),
    "frooti": ("frooti",),
    "kinley": ("kinley",),
    "redbull": ("red bull", "redbull"),
    "monster": ("monster",),
}


def brand_of(name: str) -> str | None:
    """The canonical brand a name carries, or None. Whole words only ("coke" is not in "cokeless")."""
    padded = f" {normalize_name(name)} "
    for key, spellings in BRANDS.items():
        if any(f" {spelling} " in padded for spelling in spellings):
            return key
    return None


def trusted_english(written: str, english: str | None) -> str | None:
    """The model's English reading, or None when it would change the brand of a Latin-script name.
    A name in another script (Hindi, Kannada) is exempt: a reading is its whole point."""
    english = " ".join(str(english or "").split())
    if not english:
        return None
    if not (written.isascii() and english.isascii()):
        return english
    if brand_of(written) != brand_of(english):
        return None
    return english
