"""Samsung AC/AM identifiers. Mode and composition require separate evidence."""
import re

_PATTERN = re.compile(r"(AC|AM)([0-9]{3})[A-Z]([SNX])[A-Z0-9]+")
_KINDS = {"S": "set", "N": "indoor", "X": "outdoor"}


def strip_suffix(code):
    return code.removesuffix("SY")


def parse(code):
    if not isinstance(code, str):
        return None
    base = strip_suffix(code.strip().upper())
    match = _PATTERN.fullmatch(base)
    if not match:
        return None
    series, capacity, kind = match.groups()
    return {"series": series, "capacity_kw": int(capacity) / 10,
            "kind": _KINDS[kind], "base": base}
