"""Parsing and formatting helpers for durations and byte sizes."""

from __future__ import annotations

import re

from .errors import ArboristError

_DURATION_UNITS = {
    "s": 1,
    "m": 60,
    "h": 60 * 60,
    "d": 24 * 60 * 60,
    "w": 7 * 24 * 60 * 60,
    "y": 365 * 24 * 60 * 60,
}

_SIZE_UNITS = {
    "k": 1024,
    "kb": 1024,
    "m": 1024 ** 2,
    "mb": 1024 ** 2,
    "g": 1024 ** 3,
    "gb": 1024 ** 3,
    "t": 1024 ** 4,
    "tb": 1024 ** 4,
}

_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([smhdwy]?)", re.IGNORECASE)
_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([kmgt]?i?b?|b)?", re.IGNORECASE)


def parse_duration(value: str) -> float:
    """Parse a duration like ``7d``, ``90m``, ``1d12h``, or ``3600``.

    Supported units: s (seconds), m (minutes), h (hours), d (days),
    w (weeks), y (years). A bare number is interpreted as seconds.
    """
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        raise ArboristError("empty duration")
    pos = 0
    total = 0.0
    matched_any = False
    for match in _DURATION_RE.finditer(text):
        span = match.span()
        if span[0] != pos:
            raise ArboristError(f"invalid duration: {value!r}")
        number = float(match.group(1))
        unit = (match.group(2) or "s").lower()
        total += number * _DURATION_UNITS[unit]
        pos = span[1]
        matched_any = True
    if not matched_any or pos != len(text):
        raise ArboristError(f"invalid duration: {value!r}")
    return total


def parse_bytes(value) -> int:
    """Parse a byte size like ``200MB``, ``50G``, ``512k`` or ``4096``.

    Units are powers of 1024. Accepts optional ``b``/``i`` suffixes
    (e.g. ``KiB``, ``200mb``). A bare number is interpreted as bytes.
    """
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        raise ArboristError("empty size")
    match = _SIZE_RE.fullmatch(text)
    if not match:
        raise ArboristError(f"invalid size: {value!r}")
    number = float(match.group(1))
    unit = (match.group(2) or "").lower()
    # Normalise: strip trailing "i" and "b" from binary unit names.
    unit = unit.rstrip("ib")
    if unit and unit not in _SIZE_UNITS:
        raise ArboristError(f"invalid size unit: {value!r}")
    multiplier = _SIZE_UNITS.get(unit, 1)
    return int(number * multiplier)


def format_bytes(num: int) -> str:
    """Human readable byte count, e.g. ``1.5M``."""
    if num is None:
        return "-"
    value = float(num)
    for unit in ("", "K", "M", "G", "T", "P"):
        if abs(value) < 1024.0 or unit == "P":
            if unit == "":
                return f"{int(value)}B"
            return f"{value:.1f}{unit}"
        value /= 1024.0
    return f"{value:.1f}P"


def format_age(epoch: float) -> str:
    """Return a short human readable age for an epoch timestamp."""
    if epoch is None:
        return "-"
    import time

    now = time.time()
    delta = max(0.0, now - epoch)
    seconds = int(delta)
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h"
    days = hours // 24
    if days < 365:
        return f"{days}d"
    return f"{days // 365}y"
