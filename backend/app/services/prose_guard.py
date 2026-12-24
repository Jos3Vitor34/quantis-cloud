"""The check of the model's numerals: every figure in its prose must come from Python.

`prose_figures` reads the figures of a text, and `unverified_figures` gives the ones that no audit
figure backs. The callers (executive reports and batches) own the list of what is allowed, and fall
back to the rules engine when a figure is left over.
"""

import math
import re
from collections.abc import Iterable, Iterator
from collections.abc import Set as AbstractSet
from typing import NamedTuple

_NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"
# A standalone number: not glued to a word, identifier or version string (`V2049`, `INV-20419`,
# `3.1.4`). The ruled pattern ends with `(?![A-Za-z0-9_.-])`; here a `.` may follow when no digit
# does, so a figure that ends a sentence ("... of 143,000.00.") is read whole instead of being
# skipped or cut to `143`. A comma is a boundary too, and a leading `-` belongs to the figure, so
# `-5,291.86` and `1,200,000` are read whole instead of as fragments (`291.86`, `000`) that the
# 0..10 exemption would wave through. Figures are compared unsigned (the allow-list has both).
PROSE_NUMERAL_PATTERN = re.compile(rf"(?<![A-Za-z0-9_.,-])-?{_NUMBER}(?![A-Za-z0-9_-]|[.,]\d)")
# The left side of a hyphen compound: a range ("50-100", "$900,000-$45,000", "$777-45K") or a
# number-word compound ("5,555-row", "$777-plus"). A date (`2026-11-06`) has a third part, so it
# is still not a figure.
PROSE_HYPHEN_LEFT_PATTERN = re.compile(
    rf"(?<![A-Za-z0-9_.,-])({_NUMBER})(?=-[$€£A-Za-z\d])(?!-{_NUMBER}-\d)"
)
# The right side of a plain range ("50-100", "30-60 days"); a currency symbol or a magnitude
# suffix on it is read by the other patterns.
PROSE_RANGE_PATTERN = re.compile(
    rf"(?<![A-Za-z0-9_.,-]){_NUMBER}-({_NUMBER})(?![A-Za-z0-9_-]|[.,]\d)"
)
# A figure with a magnitude suffix ("$1.2M", "143K", "2.5B", "$1.2MM", "$3bn"): an audit figure
# must round to it at the precision written (143,000 -> "143K" or "$0.14M", never "$0.15M").
PROSE_MAGNITUDE_PATTERN = re.compile(
    rf"(?<![A-Za-z0-9_.,])({_NUMBER})(MM|MN|BN|K|M|B)(?![A-Za-z0-9_])", re.IGNORECASE
)
MAGNITUDE_SCALES = {"K": 1e3, "M": 1e6, "MM": 1e6, "MN": 1e6, "B": 1e9, "BN": 1e9}
# Feature 006: a lone lowercase `m` or `b` is a million or a billion only after a currency
# ("$15m", "USD 15m"); otherwise ("15m" for minutes) the number is checked as written.
CURRENCY_ONLY_SUFFIXES = frozenset({"m", "b"})
_CURRENCY_BEFORE = re.compile(r"(?:[$€£]|\b(?:USD|EUR|GBP|BRL|CAD|AUD|JPY|CHF))\s*$")
# A spelled-out magnitude ("45 thousand", "$1.2 million"), checked at its written precision.
PROSE_WORD_MAGNITUDE_PATTERN = re.compile(
    rf"(?<![A-Za-z0-9_.,-])({_NUMBER})(\s+)(thousand|million|billion)\b", re.IGNORECASE
)
WORD_MAGNITUDE_SCALES = {"THOUSAND": 1e3, "MILLION": 1e6, "BILLION": 1e9}
# Digits with commas or points, taken whole. The other patterns skip the ones that are no English
# number, so `9.999.999,99` would pass unread: `prose_figures` reports those as unreadable.
_DIGIT_GROUPS_PATTERN = re.compile(r"(?<![A-Za-z0-9_.,])(?<![A-Za-z_]-)\d[\d.,]*")
_ENGLISH_NUMBER = re.compile(_NUMBER)
_POINT_THOUSANDS = re.compile(r"\d{1,3}(?:\.\d{3}){2,}")
# Spans that hold numbers but no quantity (Feature 006). Each is replaced by one letter before the
# figures are read, so a figure next to it is still read (`$777-Tier 1B` keeps `777`).
# A fiscal year or range: "fiscal 2025-2026", "fiscal year 2026", "FY2025-2026", "FY 2025-26".
_FISCAL_YEAR_PATTERN = re.compile(
    r"\b(?:fiscal(?:\s+year)?|FY)\s*\d{4}(?:\s*[-/]\s*(?:\d{4}|\d{2}))?\b", re.IGNORECASE
)
# A tier or document label: "Tier 1B", "Level 2M", "Phase 1K", "Appendix 2C" (never 1 billion).
_STRUCTURAL_LABEL_PATTERN = re.compile(
    r"\b(?:tier|level|phase|section|annex|appendix)\s+\d+[A-Za-z]\b", re.IGNORECASE
)
# A horizon with its time unit: "15m", "15 minutes", "45/180 days", "30-90 days". A lone `m` or
# `h` is lowercase only, so "15M" is still a magnitude. Masked only when every number in it is a
# standard horizon and no currency precedes it ("$45 days" is not a horizon).
_TIMEFRAME_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_.,$€£/-])(\d+(?:[/-]\d+)*)\s*"
    r"(?:m|h|(?i:mins?|minutes?|hrs?|hours?|days?|weeks?|months?))\b"
)
# An ISO currency code glued to a figure ("USD777,000", "777,000USD") is split off first, so the
# figure is read like "$777,000".
_GLUED_CURRENCY_BEFORE = re.compile(r"\b(USD|EUR|GBP|BRL|CAD|AUD|JPY|CHF)(?=\d)")
_GLUED_CURRENCY_AFTER = re.compile(r"(?<=\d)(USD|EUR|GBP|BRL|CAD|AUD|JPY|CHF)\b")
# Numbers inside the audit's own text (thresholds such as `Within [-5291.86, 10595.23]`) and inside
# the filename, sheet name and headers (exempted as whole tokens: `Q3_2026_...` gives 3 and 2026).
_SOURCE_NUMERAL_PATTERN = re.compile(_NUMBER)
# Benford's expected first-digit shares, in percent (digits 1..9), as the model may quote them.
BENFORD_EXPECTED_PCTS = (30.1, 17.6, 12.5, 9.7, 7.9, 6.7, 5.8, 5.1, 4.6)
# Remediation horizons ("within 30 days", "48 hours") are advice, not audit figures.
EXEMPT_TIMEFRAME_FIGURES = frozenset({14.0, 24.0, 30.0, 48.0, 60.0, 72.0, 90.0})
# Feature 006: horizons too, but only with a time unit next to them (`_TIMEFRAME_PATTERN`).
CONTEXTUAL_TIMEFRAME_FIGURES = EXEMPT_TIMEFRAME_FIGURES | frozenset(
    {15.0, 45.0, 120.0, 180.0, 365.0}
)
# Ordinary phrasing ("3-way match", "7 anomaly classes", "100%") is not a figure.
EXEMPT_PROSE_FIGURES = (
    frozenset({float(n) for n in range(11)} | {100.0})
    | EXEMPT_TIMEFRAME_FIGURES
    | frozenset(BENFORD_EXPECTED_PCTS)
)
PROSE_FIGURE_TOLERANCE = 0.01
_FLOAT_SLACK = 1e-9


class ProseFigure(NamedTuple):
    literal: str  # as written, for the error message
    value: float  # unsigned, without the magnitude suffix; NaN when it is no English number
    decimals: int
    scale: float | None  # 1e3 / 1e6 / 1e9 for a K / M / B suffix


def _prose_figure(literal: str, scale: float | None = None, suffix: str = "") -> ProseFigure:
    digits = literal.replace(",", "").removeprefix("-")
    decimals = len(digits.partition(".")[2])
    return ProseFigure(literal + suffix, float(digits), decimals, scale)


def _unreadable_figures(text: str) -> list[ProseFigure]:
    """Figures in another number format (`1.245,80`, `1.234.567`), as NaN: no audit figure."""
    literals = (match.rstrip(".,") for match in _DIGIT_GROUPS_PATTERN.findall(text))
    return [
        ProseFigure(literal, math.nan, 0, None)
        for literal in literals
        if ("," in literal and not _ENGLISH_NUMBER.fullmatch(literal))
        or _POINT_THOUSANDS.fullmatch(literal)
    ]


def _mask_timeframe(match: re.Match[str]) -> str:
    numbers = re.split(r"[/-]", match.group(1))
    if _CURRENCY_BEFORE.search(match.string, 0, match.start()) or not all(
        float(number) in CONTEXTUAL_TIMEFRAME_FIGURES for number in numbers
    ):
        return match.group(0)
    return "X"


def prose_figures(text: str) -> list[ProseFigure]:
    """Standalone figures, both sides of hyphen compounds, and magnitude-suffixed figures.

    The patterns never read the same characters: a plain figure may not touch a hyphen or a
    letter, which is exactly where a compound or a suffix starts. Fiscal years, tier labels and
    standard horizons are masked first, and a spelled-out magnitude is read once, scaled. A figure
    in another number format comes first, as one that matches nothing.
    """
    text = _GLUED_CURRENCY_AFTER.sub(r" \1", _GLUED_CURRENCY_BEFORE.sub(r"\1 ", text))
    text = _FISCAL_YEAR_PATTERN.sub("X", text)
    text = _STRUCTURAL_LABEL_PATTERN.sub("X", text)
    text = _TIMEFRAME_PATTERN.sub(_mask_timeframe, text)
    figures = _unreadable_figures(text)
    figures += [
        _prose_figure(number, WORD_MAGNITUDE_SCALES[word.upper()], space + word)
        for number, space, word in PROSE_WORD_MAGNITUDE_PATTERN.findall(text)
    ]
    text = PROSE_WORD_MAGNITUDE_PATTERN.sub("X", text)
    figures += [_prose_figure(literal) for literal in PROSE_NUMERAL_PATTERN.findall(text)]
    figures += [_prose_figure(literal) for literal in PROSE_HYPHEN_LEFT_PATTERN.findall(text)]
    figures += [_prose_figure(literal) for literal in PROSE_RANGE_PATTERN.findall(text)]
    for match in PROSE_MAGNITUDE_PATTERN.finditer(text):
        number, suffix = match.groups()
        if suffix in CURRENCY_ONLY_SUFFIXES and not _CURRENCY_BEFORE.search(text, 0, match.start()):
            figures.append(_prose_figure(number))
        else:
            figures.append(_prose_figure(number, MAGNITUDE_SCALES[suffix.upper()], suffix))
    return figures


def is_audit_figure(figure: ProseFigure, allowed: list[float]) -> bool:
    """`figure` is one of the unsigned audit figures `allowed`, at its written precision."""
    half_step = 0.5 * 10.0**-figure.decimals
    if figure.scale is None:
        scale = 1.0
        tolerance = PROSE_FIGURE_TOLERANCE if figure.decimals >= 2 else half_step
    elif figure.value == 0:
        return False  # "$0M" says nothing an audit figure could back
    else:
        scale, tolerance = figure.scale, half_step
    return any(abs(value / scale - figure.value) <= tolerance + _FLOAT_SLACK for value in allowed)


def unverified_figures(
    texts: Iterable[str], *, allowed: Iterable[float | None], exempt: AbstractSet[float]
) -> Iterator[ProseFigure]:
    """The figures of `texts` that no `allowed` figure backs at the precision they are written with.

    Ordinary phrasing (`EXEMPT_PROSE_FIGURES`) and `exempt` tokens pass as exact values.
    """
    audit = [abs(value) for value in allowed if value is not None and math.isfinite(value)]
    for text in texts:
        for figure in prose_figures(text):
            if figure.scale is None and (
                figure.value in EXEMPT_PROSE_FIGURES or figure.value in exempt
            ):
                continue
            if not is_audit_figure(figure, audit):
                yield figure


def source_numerals(text: str) -> list[float]:
    """Every number inside the audit's own text, wherever it stands."""
    return [float(match.replace(",", "")) for match in _SOURCE_NUMERAL_PATTERN.findall(text)]
