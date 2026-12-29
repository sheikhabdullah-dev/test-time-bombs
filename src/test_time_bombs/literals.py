"""Find the dates written in a source file, and move them."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
SCRIPT_FILES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")

ISO = re.compile(r"(?<![\d.])(20\d\d)([-/])(\d\d)\2(\d\d)(?!\d)")
COMPACT = re.compile(r"(?<![\w.])(20\d\d)(\d\d)(\d\d)(?=T\d|\b)(?!\.\d)")
NAMED = re.compile(r"(?<!\d)(\d{1,2})([ -])([A-Z][a-z]{2})([a-z]*)\2(20\d\d)(?!\d)")
CALL = re.compile(r"\b(?:\w+\.)*(\w+)\(\s*(20\d\d)\s*,\s*(\d{1,2})\s*,\s*(\d{1,2})(?!\d)(\))?")
EPOCH = re.compile(r"(?<![\w.])(1[5-9]\d{8}|2[01]\d{8})(\d{3})?(?![\w.])")
YEAR = re.compile(r"(?<![\w.-])(20[2-4]\d)(?![\w-]|\.\d)")


@dataclass(frozen=True)
class Literal:
    file: str
    start: int
    end: int
    line: int
    text: str
    moved: str


def _shift(year, month, day, days):
    try:
        return date(int(year), int(month), int(day)) + timedelta(days=days)
    except (ValueError, OverflowError):
        return None


def _moved(kind, match, days, zero_based):
    if kind is ISO:
        year, mark, month, day = match.groups()
        new = _shift(year, month, day, days)
        return new and f"{new.year}{mark}{new.month:02d}{mark}{new.day:02d}"
    if kind is COMPACT:
        new = _shift(*match.groups(), days)
        return new and f"{new:%Y%m%d}"
    if kind is NAMED:
        day, mark, name, rest, year = match.groups()
        if name.lower() not in MONTHS:
            return None
        new = _shift(year, MONTHS.index(name.lower()) + 1, day, days)
        if new is None:
            return None
        month = f"{new:%B}" if rest else f"{new:%b}"
        return f"{new.day:0{len(day)}d}{mark}{month}{mark}{new.year}"
    if kind is CALL:
        name, year, month, day, close = match.groups()
        base = 1 if zero_based and name in ("Date", "UTC") else 0
        new = _shift(year, int(month) + base, day, days)
        if new is None:
            return None
        head = match.group(0)[: match.start(2) - match.start(0)]
        return f"{head}{new.year}, {new.month - base}, {new.day}{close or ''}"
    if kind is EPOCH:
        seconds, millis = match.groups()
        return f"{int(seconds) + days * 86400}{millis or ''}"
    return None


def find_dates(file, text, days):
    """Return every full date in a text, with the same date moved by `days`."""
    found, taken = [], []
    for kind in (ISO, NAMED, CALL, COMPACT, EPOCH):
        for match in kind.finditer(text):
            if any(match.start() < end and start < match.end() for start, end in taken):
                continue
            moved = _moved(kind, match, days, file.endswith(SCRIPT_FILES))
            if moved:
                taken.append(match.span())
                found.append(_literal(file, text, match, moved))
    return sorted(found, key=lambda item: item.start)


def find_years(file, text, years):
    """Return every bare year in a text, with the same year moved by `years`."""
    return [_literal(file, text, match, str(int(match.group(1)) + years)) for match in YEAR.finditer(text)]


def _literal(file, text, match, moved):
    line = text.count("\n", 0, match.start()) + 1
    return Literal(file, match.start(), match.end(), line, match.group(0), moved)


def apply(text, literals):
    """Return the text with these dates moved."""
    for item in sorted(literals, key=lambda item: item.start, reverse=True):
        text = text[: item.start] + item.moved + text[item.end :]
    return text


def day_of(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).date()
