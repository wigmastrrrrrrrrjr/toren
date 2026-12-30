"""Colour themes for Tessera applications.

A :class:`Theme` is a named palette of 256-colour indices used by the Toren
TUI and the HTML/CSS renderer. Themes are plain data so apps, plugins and
tests can define their own.
"""

from __future__ import annotations

from dataclasses import dataclass, fields


@dataclass(frozen=True, slots=True)
class Theme:
    name: str
    label: str
    text: int = 252
    user_text: int = 254
    bright: int = 255
    muted: int = 245
    faint: int = 241
    rule: int = 238
    accent: int = 220
    accent_plain: int = 220
    amber: int = 178
    amber_dim: int = 178
    amber_bold: int = 178
    gold: int = 136
    logo: int = 244
    success: int = 114
    error: int = 203
    warn: int = 214
    heading: int = 255
    quote: int = 245
    think: int = 245
    bold_text: int = 255
    link: int = 220
    inline_code_fg: int = 223
    inline_code_bg: int = 236
    code_fg: int = 252
    code_bg: int = 235
    code_label_fg: int = 136
    code_label_bg: int = 236
    detail: int = 252
    input_text: int = 255
    log: int = 244
    select_bg: int = 238
    bar_empty: int = 238
    shimmer: tuple[int, ...] = (229, 226, 220, 178)
    think_ramp: tuple[int, ...] = (229, 226, 220, 178, 250, 248, 245)
    # Default document colours used by the HTML/CSS renderer.
    doc_fg: tuple[int, int, int] = (220, 220, 220)
    doc_accent: tuple[int, int, int] = (255, 191, 0)
    doc_muted: tuple[int, int, int] = (140, 140, 140)
    doc_bg: tuple[int, int, int] | None = None


def _theme(name: str, label: str, **values) -> Theme:
    return Theme(name=name, label=label, **values)


THEMES: dict[str, Theme] = {
    "minimal": _theme(
        "minimal",
        "Minimal (default)",
        text=252,
        user_text=255,
        bright=255,
        muted=245,
        faint=240,
        rule=238,
        accent=110,
        accent_plain=110,
        amber=110,
        amber_dim=67,
        amber_bold=153,
        gold=239,
        logo=240,
        success=114,
        error=203,
        warn=215,
        heading=255,
        quote=245,
        think=242,
        bold_text=255,
        link=110,
        inline_code_fg=250,
        inline_code_bg=236,
        code_fg=252,
        code_bg=235,
        code_label_fg=110,
        code_label_bg=236,
        detail=252,
        input_text=255,
        log=244,
        select_bg=237,
        bar_empty=238,
        shimmer=(153, 117, 110, 75),
        think_ramp=(153, 117, 110, 75, 245, 245, 245),
        doc_fg=(226, 230, 236),
        doc_accent=(110, 168, 254),
        doc_muted=(140, 148, 160),
    ),
    "amber": _theme("amber", "Amber (default)"),
    "ocean": _theme(
        "ocean",
        "Ocean",
        text=195,
        user_text=231,
        bright=231,
        muted=110,
        faint=67,
        rule=24,
        accent=81,
        accent_plain=81,
        amber=117,
        amber_dim=117,
        amber_bold=117,
        gold=31,
        logo=67,
        success=79,
        error=204,
        warn=215,
        heading=231,
        quote=110,
        think=110,
        bold_text=231,
        link=81,
        inline_code_fg=159,
        inline_code_bg=24,
        code_fg=195,
        code_bg=23,
        code_label_fg=39,
        code_label_bg=24,
        detail=195,
        input_text=231,
        log=67,
        select_bg=24,
        bar_empty=24,
        shimmer=(159, 117, 81, 39),
        think_ramp=(159, 117, 81, 39, 75, 110, 110),
        doc_fg=(210, 230, 245),
        doc_accent=(90, 200, 255),
        doc_muted=(120, 150, 170),
    ),
    "forest": _theme(
        "forest",
        "Forest",
        text=192,
        user_text=231,
        bright=231,
        muted=107,
        faint=65,
        rule=22,
        accent=150,
        accent_plain=150,
        amber=114,
        amber_dim=114,
        amber_bold=114,
        gold=58,
        logo=65,
        success=114,
        error=203,
        warn=179,
        heading=231,
        quote=107,
        think=107,
        bold_text=231,
        link=150,
        inline_code_fg=191,
        inline_code_bg=22,
        code_fg=192,
        code_bg=22,
        code_label_fg=107,
        code_label_bg=22,
        detail=192,
        input_text=231,
        log=65,
        select_bg=22,
        bar_empty=22,
        shimmer=(191, 150, 114, 78),
        think_ramp=(191, 150, 114, 78, 107, 107, 107),
        doc_fg=(215, 235, 215),
        doc_accent=(120, 200, 100),
        doc_muted=(130, 155, 130),
    ),
    "sakura": _theme(
        "sakura",
        "Sakura",
        text=255,
        user_text=255,
        bright=231,
        muted=182,
        faint=96,
        rule=53,
        accent=218,
        accent_plain=218,
        amber=211,
        amber_dim=211,
        amber_bold=211,
        gold=95,
        logo=96,
        success=114,
        error=204,
        warn=216,
        heading=231,
        quote=182,
        think=182,
        bold_text=231,
        link=218,
        inline_code_fg=224,
        inline_code_bg=53,
        code_fg=255,
        code_bg=52,
        code_label_fg=211,
        code_label_bg=53,
        detail=255,
        input_text=231,
        log=96,
        select_bg=53,
        bar_empty=53,
        shimmer=(255, 224, 218, 211),
        think_ramp=(255, 224, 218, 211, 182, 182, 182),
        doc_fg=(250, 230, 240),
        doc_accent=(255, 130, 190),
        doc_muted=(180, 140, 160),
    ),
    "matrix": _theme(
        "matrix",
        "Matrix",
        text=118,
        user_text=120,
        bright=120,
        muted=71,
        faint=28,
        rule=22,
        accent=82,
        accent_plain=82,
        amber=118,
        amber_dim=71,
        amber_bold=118,
        gold=28,
        logo=28,
        success=120,
        error=203,
        warn=190,
        heading=120,
        quote=71,
        think=71,
        bold_text=120,
        link=82,
        inline_code_fg=120,
        inline_code_bg=22,
        code_fg=118,
        code_bg=22,
        code_label_fg=82,
        code_label_bg=22,
        detail=118,
        input_text=120,
        log=71,
        select_bg=22,
        bar_empty=22,
        shimmer=(120, 118, 82, 46),
        think_ramp=(120, 118, 82, 46, 71, 71, 71),
        doc_fg=(130, 230, 130),
        doc_accent=(80, 255, 120),
        doc_muted=(75, 140, 85),
        doc_bg=(0, 12, 0),
    ),
    "mono": _theme(
        "mono",
        "Monochrome",
        text=250,
        user_text=255,
        bright=255,
        muted=242,
        faint=238,
        rule=237,
        accent=255,
        accent_plain=250,
        amber=250,
        amber_dim=245,
        amber_bold=255,
        gold=240,
        logo=240,
        success=255,
        error=255,
        warn=255,
        heading=255,
        quote=242,
        think=242,
        bold_text=255,
        link=255,
        inline_code_fg=255,
        inline_code_bg=237,
        code_fg=250,
        code_bg=236,
        code_label_fg=242,
        code_label_bg=237,
        detail=250,
        input_text=255,
        log=240,
        select_bg=238,
        bar_empty=238,
        shimmer=(255, 250, 245, 240),
        think_ramp=(255, 250, 245, 240, 242, 242, 242),
        doc_fg=(235, 235, 235),
        doc_accent=(255, 255, 255),
        doc_muted=(160, 160, 160),
    ),
    "paper": _theme(
        "paper",
        "Paper (light)",
        text=238,
        user_text=235,
        bright=234,
        muted=243,
        faint=247,
        rule=250,
        accent=25,
        accent_plain=25,
        amber=31,
        amber_dim=31,
        amber_bold=25,
        gold=94,
        logo=247,
        success=28,
        error=160,
        warn=130,
        heading=234,
        quote=243,
        think=243,
        bold_text=234,
        link=25,
        inline_code_fg=89,
        inline_code_bg=254,
        code_fg=238,
        code_bg=254,
        code_label_fg=31,
        code_label_bg=254,
        detail=238,
        input_text=234,
        log=243,
        select_bg=253,
        bar_empty=252,
        shimmer=(25, 31, 94, 240),
        think_ramp=(25, 31, 94, 240, 243, 243, 243),
        doc_fg=(40, 40, 45),
        doc_accent=(20, 90, 170),
        doc_muted=(120, 120, 125),
    ),
}

THEME_ALIASES = {
    "default": "minimal",
    "modern": "minimal",
    "clean": "minimal",
    "warm": "amber",
    "gold": "amber",
    "blue": "ocean",
    "sea": "ocean",
    "green": "forest",
    "pink": "sakura",
    "rose": "sakura",
    "light": "paper",
    "monochrome": "mono",
}


def theme_names() -> list[str]:
    return list(THEMES.keys())


def resolve_theme_name(name: object) -> str:
    key = str(name or "").strip().lower()
    key = THEME_ALIASES.get(key, key)
    return key if key in THEMES else "minimal"


def get_theme(name: object = "minimal") -> Theme:
    return THEMES[resolve_theme_name(name)]


def register_theme(theme: Theme) -> None:
    """Register or replace a theme by name (used by plugins)."""
    if not isinstance(theme, Theme):
        raise TypeError("theme must be a Theme instance")
    THEMES[theme.name] = theme


def theme_to_dict(theme: Theme) -> dict:
    return {field.name: getattr(theme, field.name) for field in fields(theme)}


__all__ = [
    "Theme",
    "THEMES",
    "THEME_ALIASES",
    "theme_names",
    "resolve_theme_name",
    "get_theme",
    "register_theme",
    "theme_to_dict",
]
