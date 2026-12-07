"""The Owner's order for menu category names (the free-text `group` on a sell item)."""


def order_groups(used: set[str], saved: list[str]) -> list[str]:
    """Saved names that are still in use come first, in the saved order (matched ignoring case);
    every other name follows, A to Z. A blank group ("Other") is never listed here: screens put it
    last."""
    by_lower = {name.lower(): name for name in used}
    result: list[str] = []
    for name in saved:
        real = by_lower.pop(name.strip().lower(), None)
        if real is not None:
            result.append(real)
    result.extend(sorted(by_lower.values(), key=str.lower))
    return result
