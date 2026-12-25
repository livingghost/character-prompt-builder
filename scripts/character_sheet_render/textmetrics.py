"""English text measurement and SVG text for character sheet boards."""
from __future__ import annotations

import html
import textwrap
import unicodedata
from typing import Any


INK = "#26221c"
PAPER = "#f5f2ec"
PANEL = "#ffffff"
MUTED = "#6b6458"
SOFT = "#ece7dd"
DISABLED = "#f1eee8"
SCAFFOLD_GUIDE = "#b3261e"
REFERENCE_GUIDE = "#e9eef1"
FONT_FAMILY = "'DejaVu Sans', Arial, Helvetica, sans-serif"
LATIN_TEXT_UNIT = 0.62


class SvgDrawing(list[str]):
    """Vector fragments owned by one sheet plan."""


def latin_label(value: Any, *, owner: str = "label") -> str:
    """Return one printable ASCII label, or name the label that is not English."""
    text = " ".join(str(value or "").split())
    bad = sorted({ch for ch in text if not (0x20 <= ord(ch) <= 0x7E)})
    if bad:
        shown = ", ".join(f"{ch!r} (U+{ord(ch):04X})" for ch in bad)
        raise ValueError(
            f"{owner} is printed on the sheet and must use English (ASCII) text; "
            f"non-ASCII characters: {shown}: {text!r}"
        )
    return text


def estimated_text_units(value: str) -> float:
    """Estimate rendered advance width in em-weighted units.

    Latin glyphs average about 0.62 em. Zero-width combining marks count for
    nothing.
    """
    return LATIN_TEXT_UNIT * sum(1 for ch in value if not unicodedata.combining(ch))


def wrap_lines(value: str, *, width_px: int, font_size: int, max_lines: int) -> list[str]:
    """Wrap complete text and reject any layout that would omit a line."""

    value = " ".join(value.split())
    latin_label(value)
    if not value:
        return []
    average_unit = estimated_text_units(value) / max(1, len(value))
    characters = max(8, int(width_px / max(1.0, font_size * average_unit)))
    lines = textwrap.wrap(
        value,
        width=characters,
        break_long_words=False,
        break_on_hyphens=True,
    )
    if len(lines) > max_lines:
        raise ValueError(
            f"text does not fit without omission at {font_size}px in "
            f"{width_px}px x {max_lines} lines: {value!r}"
        )
    return lines


def fit_wrapped_text(
    value: str,
    *,
    width_px: int,
    base_size: int,
    available_height: int,
    minimum_size: int = 9,
) -> tuple[int, list[str], int]:
    """Shrink text and grow the line count until the full wording fits.

    Returns (font_size, lines, line_height). Model-facing wording is never
    clipped or elided; if the complete value cannot fit at the minimum size,
    rendering fails with a precise error.
    """
    normalized = " ".join(value.split())
    latin_label(normalized)
    size = base_size
    while True:
        line_height = size + 3
        max_lines = max(1, available_height // line_height)
        average_unit = estimated_text_units(normalized) / max(1, len(normalized))
        characters = max(8, int(width_px / max(1.0, size * average_unit)))
        lines = textwrap.wrap(
            normalized,
            width=characters,
            break_long_words=False,
            break_on_hyphens=True,
        )
        if len(lines) <= max_lines:
            return size, lines, line_height
        if size <= minimum_size:
            raise ValueError(
                f"text does not fit without omission at minimum {minimum_size}px "
                f"in {width_px}px x {available_height}px: {normalized!r}"
            )
        size -= 1


def fit_title_size(value: str, width_px: int, base_size: int, minimum_size: int = 10) -> int:
    """Pick the largest header font size whose estimated width fits the band."""
    size = base_size
    while size > minimum_size and estimated_text_units(value) * size > width_px:
        size -= 1
    return size


def make_svg_text(
    svg: SvgDrawing,
    x: float,
    y: float,
    value: Any,
    size: int,
    *,
    anchor: str = "start",
    weight: str = "700",
    fill: str = INK,
    owner: str = "board text",
) -> None:
    text = latin_label(value, owner=owner)
    svg.append(
        f'<text x="{x}" y="{y}" font-family="{FONT_FAMILY}" '
        f'font-size="{size}" font-weight="{weight}" fill="{fill}" '
        f'text-anchor="{anchor}">{html.escape(text)}</text>'
    )


def make_wrapped_svg_text(
    svg: SvgDrawing,
    x: float,
    y: float,
    value: str,
    size: int,
    *,
    width_px: int,
    max_lines: int,
    line_height: int,
    anchor: str = "middle",
    weight: str = "400",
    fill: str = MUTED,
    owner: str = "board caption",
) -> None:
    lines = wrap_lines(latin_label(value, owner=owner), width_px=width_px, font_size=size, max_lines=max_lines)
    if not lines:
        return
    for index, line in enumerate(lines):
        make_svg_text(
            svg,
            x,
            y + index * line_height,
            line,
            size,
            anchor=anchor,
            weight=weight,
            fill=fill,
            owner=owner,
        )
