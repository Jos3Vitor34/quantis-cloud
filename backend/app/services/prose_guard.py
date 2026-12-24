"""The check of the model's numerals: every figure in its prose must come from Python.

`prose_figures` reads the figures of a text, and `unverified_figures` gives the ones that no audit
figure backs. The callers (executive reports and batches) own the list of what is allowed, and fall
back to the rules engine when a figure is left over. Each language has its own table, because
`1.245` is a small number in English and a large one in Portuguese (specs/domain.md section 2.5).
"""

import math
import re
import unicodedata
from collections.abc import Iterable, Iterator
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import NamedTuple

from app.schemas.text import ProseLanguage

# Benford's expected first-digit shares, in percent (digits 1..9), as the model may quote them.
BENFORD_EXPECTED_PCTS = (30.1, 17.6, 12.5, 9.7, 7.9, 6.7, 5.8, 5.1, 4.6)
# Remediation horizons ("within 30 days", "48 hours") are advice, not audit figures.
EXEMPT_TIMEFRAME_FIGURES = frozenset({14.0, 24.0, 30.0, 48.0, 60.0, 72.0, 90.0})
# Feature 006: horizons too, but only with a time unit next to them (`_Table.timeframe`).
CONTEXTUAL_TIMEFRAME_FIGURES = EXEMPT_TIMEFRAME_FIGURES | frozenset(
    {15.0, 45.0, 120.0, 180.0, 365.0}
)
_SMALL_FIGURES = frozenset(float(n) for n in range(11))
# Ordinary phrasing ("3-way match", "7 anomaly classes", "100%") is not a figure.
EXEMPT_PROSE_FIGURES = (
    _SMALL_FIGURES | {100.0} | EXEMPT_TIMEFRAME_FIGURES | frozenset(BENFORD_EXPECTED_PCTS)
)
PROSE_FIGURE_TOLERANCE = 0.01
_FLOAT_SLACK = 1e-9

MAGNITUDE_SCALES = {"K": 1e3, "M": 1e6, "MM": 1e6, "MN": 1e6, "B": 1e9, "BN": 1e9}
# Feature 006: a lone lowercase `m` or `b` is a million or a billion only after a currency
# ("$15m", "USD 15m"); otherwise ("15m" for minutes) the number is checked as written.
CURRENCY_ONLY_SUFFIXES = frozenset({"m", "b"})
_CURRENCY_BEFORE = re.compile(r"(?:[$€£]|\b(?:USD|EUR|GBP|BRL|CAD|AUD|JPY|CHF))\s*$")
# An ISO currency code glued to a figure ("USD777,000", "777,000USD") is split off first, so the
# figure is read like "$777,000".
_GLUED_CURRENCY_BEFORE = re.compile(r"\b(USD|EUR|GBP|BRL|CAD|AUD|JPY|CHF)(?=\d)")
_GLUED_CURRENCY_AFTER = re.compile(r"(?<=\d)(USD|EUR|GBP|BRL|CAD|AUD|JPY|CHF)\b")
# Digits with commas or points, taken whole. The other patterns skip the ones that are no number
# of the language, so an invented `9.999.999,99` would pass unread: `_unreadable` reports them.
_DIGIT_GROUPS = re.compile(r"(?<![A-Za-z0-9_.,])(?<![A-Za-z_]-)\d[\d.,]*")
# A CNPJ or a CPF: an identifier, like `INV-20419`, in either language.
_TAX_ID = re.compile(r"(?<![\w.,-])(?:\d{2}\.\d{3}\.\d{3}/\d{4}|\d{3}\.\d{3}\.\d{3})-\d{2}(?!\w)")


@dataclass(frozen=True, slots=True)
class _Table:
    """How one language writes figures, and what holds a number but is no figure."""

    decimal: str
    thousands: str
    number: re.Pattern[str]
    # `10.000` where the comma is the thousands mark: ten thousand in the other format, read here
    # as ten, which the exemptions wave through. Nobody writes ten with three decimals.
    other_thousands: re.Pattern[str]
    # A standalone number: not glued to a word, identifier or version string (`V2049`,
    # `INV-20419`, `3.1.4`). A `.` may follow when no digit does, so a figure that ends a sentence
    # ("... of 143,000.00.") is read whole instead of being skipped or cut to `143`. A comma is a
    # boundary too, and a leading `-` belongs to the figure, so `-5,291.86` and `1,200,000` are
    # read whole instead of as fragments (`291.86`, `000`) that the 0..10 exemption would wave
    # through. Figures are compared unsigned (the allow-list has both).
    numeral: re.Pattern[str]
    # The left side of a hyphen compound: a range ("50-100", "$900,000-$45,000", "$777-45K") or a
    # number-word compound ("5,555-row", "$777-plus"). A date (`2026-11-06`) has a third part, so
    # it is still not a figure.
    hyphen_left: re.Pattern[str]
    # The right side of a plain range ("50-100", "30-60 days"); a currency symbol or a magnitude
    # suffix on it is read by the other patterns.
    range_right: re.Pattern[str]
    # A figure with a magnitude suffix ("$1.2M", "143K", "2.5B", "$1.2MM", "$3bn"): an audit
    # figure must round to it at the precision written (143,000 -> "143K" or "$0.14M", never
    # "$0.15M").
    magnitude: re.Pattern[str]
    # A spelled-out magnitude ("45 thousand", "$1.2 million"), checked the same way.
    word_magnitude: re.Pattern[str]
    word_scales: dict[str, float]
    # Spans that hold numbers but no quantity (Feature 006). Each is replaced by one letter before
    # the figures are read, so a figure next to it is still read (`$777-Tier 1B` keeps `777`).
    spans: tuple[re.Pattern[str], ...]
    # A horizon with its time unit: "15m", "15 minutes", "45/180 days", "30-90 days". A lone `m`
    # or `h` is lowercase only, so "15M" is still a magnitude. Masked only when every number in it
    # is in `horizons` and no currency precedes it ("$45 days" is not a horizon).
    timeframe: re.Pattern[str]
    timeframe_separator: re.Pattern[str]
    horizons: frozenset[float]


def _table(
    *,
    decimal: str,
    thousands: str,
    number: str,
    word_scales: dict[str, float],
    spans: tuple[str, ...],
    time_units: str,
    timeframe_separator: str,
    horizons: frozenset[float],
) -> _Table:
    before, after = r"(?<![A-Za-z0-9_.,-])", r"(?![A-Za-z0-9_-]|[.,]\d)"
    words = "|".join(sorted(word_scales, key=len, reverse=True))
    return _Table(
        decimal=decimal,
        thousands=thousands,
        number=re.compile(number),
        other_thousands=re.compile(rf"[1-9]\d{{0,2}}{re.escape(decimal)}\d\d0"),
        numeral=re.compile(rf"{before}-?{number}{after}"),
        hyphen_left=re.compile(rf"{before}({number})(?=-[$€£A-Za-z\d])(?!-{number}-\d)"),
        range_right=re.compile(rf"{before}{number}-({number}){after}"),
        magnitude=re.compile(
            rf"(?<![A-Za-z0-9_.,])({number})(MM|MN|BN|K|M|B)(?![A-Za-z0-9_])", re.IGNORECASE
        ),
        word_magnitude=re.compile(rf"{before}({number})(\s*)({words})\b", re.IGNORECASE),
        word_scales=word_scales,
        spans=tuple(re.compile(span, re.IGNORECASE) for span in spans),
        timeframe=re.compile(
            rf"(?<![A-Za-z0-9_.,$€£/-])(\d+(?:{timeframe_separator}\d+)*)\s*"
            rf"(?:m|h|(?i:{time_units}))\b"
        ),
        timeframe_separator=re.compile(timeframe_separator),
        horizons=horizons,
    )


_ENGLISH_NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"
# A year or a range of years after what makes it a fiscal one.
_YEARS = r"\s*\d{4}(?:\s*[-/]\s*(?:\d{4}|\d{2}))?\b"

_TABLES: dict[ProseLanguage, _Table] = {
    "en": _table(
        decimal=".",
        thousands=",",
        number=_ENGLISH_NUMBER,
        word_scales={"THOUSAND": 1e3, "MILLION": 1e6, "BILLION": 1e9},
        spans=(
            # "fiscal 2025-2026", "fiscal year 2026", "FY2025-2026", "FY 2025-26".
            rf"\b(?:fiscal(?:\s+year)?|FY){_YEARS}",
            # "Tier 1B", "Level 2M", "Phase 1K", "Appendix 2C" (never 1 billion).
            r"\b(?:tier|level|phase|section|annex|appendix)\s+\d+[A-Za-z]\b",
        ),
        time_units=r"mins?|minutes?|hrs?|hours?|days?|weeks?|months?",
        timeframe_separator=r"[/-]",
        horizons=CONTEXTUAL_TIMEFRAME_FIGURES,
    ),
    "pt-BR": _table(
        decimal=",",
        thousands=".",
        number=r"(?:[1-9]\d{0,2}(?:\.\d{3})+|\d+)(?:,\d+)?",
        word_scales={
            **dict.fromkeys(("MIL", "MILHAR", "MILHARES"), 1e3),
            **dict.fromkeys(("MI", "MILHÃO", "MILHAO", "MILHÕES", "MILHOES"), 1e6),
            **dict.fromkeys(("BI", "BILHÃO", "BILHAO", "BILHÕES", "BILHOES"), 1e9),
            **dict.fromkeys(("TRI", "TRILHÃO", "TRILHAO", "TRILHÕES", "TRILHOES"), 1e12),
        },
        spans=(
            # "31/12/2026"
            r"(?<![\d/])(?:0?[1-9]|[12]\d|3[01])/(?:0?[1-9]|1[0-2])/\d{4}(?![\d/])",
            # "exercício fiscal de 2026", "ano fiscal 2025-2026", "ano-calendário 2026", "AF 2026"
            r"\b(?:exerc[íi]cio(?:\s+(?:fiscal|social))?(?:\s+de)?"
            rf"|ano[\s-](?:fiscal|calend[áa]rio)(?:\s+de)?|FY|AF|EF){_YEARS}",
            r"\b(?:n[íi]vel|fase|se[çc][ãa]o|anexo|ap[êe]ndice|camada|etapa|tier)\s+\d+[A-Za-z]\b",
        ),
        time_units=r"min|minutos?|horas?|dias?|semanas?|m[êe]s|meses",
        # "45/180 dias", "45 a 180 dias"
        timeframe_separator=r"(?:[/-]|\s+a\s+)",
        # A small number is ordinary phrasing beside a usual one: "5 a 15 dias".
        horizons=CONTEXTUAL_TIMEFRAME_FIGURES | _SMALL_FIGURES,
    ),
}
# Numbers inside the audit's own text (thresholds such as `Within [-5291.86, 10595.23]`), which the
# rules engine writes in English, and inside the filename, sheet name and headers (exempted as whole
# tokens: `Q3_2026_...` gives 3 and 2026).
_SOURCE_NUMERAL = re.compile(_ENGLISH_NUMBER)


class ProseFigure(NamedTuple):
    literal: str  # as written, for the error message
    value: float  # unsigned, without the magnitude; NaN when it is no number of the language
    decimals: int
    scale: float | None  # 1e3 / 1e6 / 1e9 for a K / M / B suffix


def _figure(
    table: _Table, literal: str, scale: float | None = None, suffix: str = ""
) -> ProseFigure:
    digits = literal.removeprefix("-").replace(table.thousands, "").replace(table.decimal, ".")
    decimals = len(digits.partition(".")[2])
    return ProseFigure(literal + suffix, float(digits), decimals, scale)


def _is_unreadable(table: _Table, literal: str) -> bool:
    """The digits are a figure, but not in the number format of the language.

    `1.2.3` is a version, so points alone make a figure only once, or between groups of three.
    """
    if table.number.fullmatch(literal):
        return table.other_thousands.fullmatch(literal) is not None
    return (
        "," in literal
        or literal.count(".") == 1
        or re.fullmatch(r"\d{1,3}(?:\.\d{3})+", literal) is not None
    )


def _mask_timeframe(table: _Table, match: re.Match[str]) -> str:
    numbers = table.timeframe_separator.split(match.group(1))
    if _CURRENCY_BEFORE.search(match.string, 0, match.start()) or not all(
        float(number) in table.horizons for number in numbers
    ):
        return match.group(0)
    return "X"


def prose_figures(text: str, language: ProseLanguage) -> list[ProseFigure]:
    """Standalone figures, both sides of hyphen compounds, and magnitude-suffixed figures.

    The patterns never read the same characters: a plain figure may not touch a hyphen or a
    letter, which is exactly where a compound or a suffix starts. Fiscal years, tier labels and
    standard horizons are masked first, and so is a figure in another number format, which counts
    as one that matches nothing. A spelled-out magnitude is read once, scaled.
    """
    table = _TABLES[language]
    text = unicodedata.normalize("NFC", text)
    text = _GLUED_CURRENCY_AFTER.sub(r" \1", _GLUED_CURRENCY_BEFORE.sub(r"\1 ", text))
    for span in (_TAX_ID, *table.spans):
        text = span.sub("X", text)
    text = table.timeframe.sub(lambda match: _mask_timeframe(table, match), text)
    figures: list[ProseFigure] = []

    def mask_unreadable(match: re.Match[str]) -> str:
        literal = match.group(0).rstrip(".,")
        if not _is_unreadable(table, literal):
            return match.group(0)
        figures.append(ProseFigure(literal, math.nan, 0, None))
        return "X" + match.group(0)[len(literal) :]

    text = _DIGIT_GROUPS.sub(mask_unreadable, text)
    figures += [
        _figure(table, number, table.word_scales[word.upper()], space + word)
        for number, space, word in table.word_magnitude.findall(text)
    ]
    text = table.word_magnitude.sub("X", text)
    for pattern in (table.numeral, table.hyphen_left, table.range_right):
        figures += [_figure(table, literal) for literal in pattern.findall(text)]
    for match in table.magnitude.finditer(text):
        number, suffix = match.groups()
        if suffix in CURRENCY_ONLY_SUFFIXES and not _CURRENCY_BEFORE.search(text, 0, match.start()):
            figures.append(_figure(table, number))
        else:
            figures.append(_figure(table, number, MAGNITUDE_SCALES[suffix.upper()], suffix))
    return figures


def is_audit_figure(figure: ProseFigure, allowed: list[float]) -> bool:
    """`figure` is one of the unsigned audit figures `allowed`, at its written precision."""
    half_step = 0.5 * 10.0**-figure.decimals
    if figure.scale is None:
        scale = 1.0
        # Three decimals may be thousands of the other format (`55,007` is not row 55).
        exact = figure.decimals < 2 or figure.decimals == 3
        tolerance = half_step if exact else PROSE_FIGURE_TOLERANCE
    elif figure.value == 0:
        return False  # "$0M" says nothing an audit figure could back
    else:
        scale, tolerance = figure.scale, half_step
    return any(abs(value / scale - figure.value) <= tolerance + _FLOAT_SLACK for value in allowed)


def unverified_figures(
    texts: Iterable[str],
    *,
    allowed: Iterable[float | None],
    exempt: AbstractSet[float],
    language: ProseLanguage,
) -> Iterator[ProseFigure]:
    """The figures of `texts` that no `allowed` figure backs at the precision they are written with.

    Ordinary phrasing (`EXEMPT_PROSE_FIGURES`) and `exempt` tokens pass as exact values.
    """
    audit = [abs(value) for value in allowed if value is not None and math.isfinite(value)]
    for text in texts:
        for figure in prose_figures(text, language):
            if figure.scale is None and (
                figure.value in EXEMPT_PROSE_FIGURES or figure.value in exempt
            ):
                continue
            if not is_audit_figure(figure, audit):
                yield figure


def source_numerals(text: str) -> list[float]:
    """Every number inside the audit's own text, wherever it stands."""
    return [float(match.replace(",", "")) for match in _SOURCE_NUMERAL.findall(text)]
