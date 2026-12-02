"""Answer normalisation and equivalence: "3/4", "0.75", "75%" and "three quarters" are equal."""

from __future__ import annotations

import re
from fractions import Fraction

_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}
_DENOM_WORDS = {"half": 2, "halves": 2, "third": 3, "thirds": 3, "quarter": 4, "quarters": 4, "fourth": 4,
                "fourths": 4, "fifth": 5, "fifths": 5, "sixth": 6, "sixths": 6, "eighth": 8, "eighths": 8,
                "tenth": 10, "tenths": 10}
_NUM = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:\s*/\s*-?\d+(?:\.\d+)?)?%?")


def normalize_text(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r"[\s ]+", " ", s)
    s = re.sub(r"[^\w\s./%-]", "", s)
    return s.strip(" .")


def parse_number(token: str) -> Fraction | None:
    token = token.strip().replace(" ", "").replace(",", "")
    pct = token.endswith("%")
    token = token.rstrip("%")
    try:
        if "/" in token:
            a, b = token.split("/", 1)
            val = Fraction(a) / Fraction(b)
        else:
            val = Fraction(token)
    except (ValueError, ZeroDivisionError):
        return None
    return val / 100 if pct else val


def numbers_in(text: str) -> list[Fraction]:
    """All numeric values mentioned in text, including simple number words and fractions."""
    vals = [v for v in (parse_number(m.group(0)) for m in _NUM.finditer(text)) if v is not None]
    words = re.findall(r"[a-z]+", text.lower())
    for i, w in enumerate(words):
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if w in ("a", "an", "one") and nxt in ("half", "third", "quarter", "fourth", "fifth", "tenth"):
            vals.append(Fraction(1, _DENOM_WORDS[nxt]))      # "a half", "one quarter"
        elif w in _WORDS and nxt in _DENOM_WORDS:
            vals.append(Fraction(_WORDS[w], _DENOM_WORDS[nxt]))  # "three quarters" is 3/4, not 3
        elif w in _WORDS:
            vals.append(Fraction(_WORDS[w]))
    return vals


_ASSIGN = re.compile(r"^\s*[a-z]\w*\s*=\s*", re.I)          # "x = 5"
_UNITS = re.compile(r"\s*(?:[a-z]+\^?\d?\s*){0,2}$", re.I)  # trailing "cm^2", "amps", "A"


def _standalone_number(text: str) -> Fraction | None:
    """The value of a message that is *only* a number (optionally `x =` and units)."""
    core = _ASSIGN.sub("", text.strip().rstrip("."))
    v = parse_number(core)
    if v is not None:
        return v
    stripped = _UNITS.sub("", core) if re.search(r"\d", core) else core
    v = parse_number(stripped)
    if v is not None:
        return v
    # Entirely number words ("three quarters", "twelve").
    words = re.findall(r"[a-z]+", core.lower())
    if words and all(w in _WORDS or w in _DENOM_WORDS or w in ("a", "an", "and") for w in words):
        nums = numbers_in(core)
        return nums[0] if len(nums) == 1 else None
    return None


def equivalent(given: str, expected: str, tol: float = 1e-6) -> bool:
    e = parse_number(expected)
    if e is not None:
        g = _standalone_number(given)
        return g is not None and abs(float(g - e)) <= tol * max(1, abs(float(e)))
    return normalize_text(given) == normalize_text(expected)
