from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Literal

ThemeMode = Literal["follow_system", "light", "dark"]
THEME_MODES: tuple[str, ...] = ("follow_system", "light", "dark")

ThemeStyle = Literal["simple_white", "eye_green", "business_blue", "graphite_night", "glacier_blue", "misty_green"]
THEME_STYLES: tuple[str, ...] = (
    "simple_white",
    "eye_green",
    "business_blue",
    "graphite_night",
    "glacier_blue",
    "misty_green",
)
THEME_STYLE_LABELS = {
    "simple_white": "简约白",
    "eye_green": "护眼豆沙",
    "business_blue": "商务蓝灰",
    "graphite_night": "石墨夜",
    "glacier_blue": "冰川蓝",
    "misty_green": "雾松绿",
}

GlassStrength = Literal["standard", "glass", "transparent"]
GLASS_STRENGTHS: tuple[str, ...] = ("standard", "glass", "transparent")
GLASS_STRENGTH_LABELS = {
    "standard": "标准",
    "glass": "玻璃",
    "transparent": "通透",
}

AccentColor = Literal["auto", "blue", "cyan", "green", "orange", "purple"]
ACCENT_COLORS: tuple[str, ...] = ("auto", "blue", "cyan", "green", "orange", "purple")
ACCENT_COLOR_LABELS = {
    "auto": "自动",
    "blue": "蓝",
    "cyan": "青",
    "green": "绿",
    "orange": "橙",
    "purple": "紫",
}


def normalize_theme_mode(value: str | None) -> ThemeMode:
    text = (value or "").strip().lower()
    if text in THEME_MODES:
        return text  # type: ignore[return-value]
    return "follow_system"


def normalize_theme_style(value: str | None) -> ThemeStyle:
    text = (value or "").strip().lower()
    if text in THEME_STYLES:
        return text  # type: ignore[return-value]
    return "eye_green"


def normalize_glass_strength(value: str | None) -> GlassStrength:
    text = (value or "").strip().lower()
    if text in GLASS_STRENGTHS:
        return text  # type: ignore[return-value]
    return "glass"


def normalize_accent_color(value: str | None) -> AccentColor:
    text = (value or "").strip().lower()
    if text in ACCENT_COLORS:
        return text  # type: ignore[return-value]
    return "auto"


@dataclass(frozen=True, slots=True)
class AppearanceSettings:
    window_bg: str
    font_size: int
    item_bg: str
    item_selected_bg: str
    show_scrollbar: bool
    item_antialias: bool
    theme_style: ThemeStyle = "eye_green"
    glass_strength: GlassStrength = "glass"
    accent_color: AccentColor = "auto"
    backdrop_blur: bool = True
    show_item_type: bool = False


def default_appearance_settings() -> AppearanceSettings:
    return AppearanceSettings(
        window_bg="#e9f1ea",
        font_size=13,
        item_bg="#ffffff",
        item_selected_bg="#a9cdb4",
        show_scrollbar=True,
        item_antialias=True,
        theme_style="eye_green",
        glass_strength="transparent",
        accent_color="auto",
        backdrop_blur=True,
        show_item_type=False,
    )


def default_dark_appearance_settings() -> AppearanceSettings:
    return AppearanceSettings(
        window_bg="#1d2430",
        font_size=13,
        item_bg="#27303f",
        item_selected_bg="#32445c",
        show_scrollbar=True,
        item_antialias=True,
        theme_style="graphite_night",
        glass_strength="transparent",
        accent_color="auto",
        backdrop_blur=True,
        show_item_type=False,
    )



def resolve_dark_mode(mode: ThemeMode, system_dark: bool) -> bool:
    if mode == "dark":
        return True
    if mode == "light":
        return False
    return bool(system_dark)


def effective_appearance(
    mode: ThemeMode,
    user_appearance: AppearanceSettings,
    system_dark: bool,
) -> AppearanceSettings:
    """Return the appearance to render: dark palette when dark is in effect,
    otherwise the user's customized (light) palette."""
    if resolve_dark_mode(mode, system_dark):
        dark = default_dark_appearance_settings()
        return replace(
            dark,
            font_size=max(10, min(28, int(user_appearance.font_size))),
            show_scrollbar=bool(user_appearance.show_scrollbar),
            item_antialias=bool(user_appearance.item_antialias),
            theme_style=normalize_theme_style(user_appearance.theme_style),
            glass_strength=normalize_glass_strength(user_appearance.glass_strength),
            accent_color=normalize_accent_color(user_appearance.accent_color),
            backdrop_blur=bool(getattr(user_appearance, "backdrop_blur", True)),
            show_item_type=bool(getattr(user_appearance, "show_item_type", False)),
        )
    return replace(
        user_appearance,
        theme_style=normalize_theme_style(user_appearance.theme_style),
        glass_strength=normalize_glass_strength(user_appearance.glass_strength),
        accent_color=normalize_accent_color(user_appearance.accent_color),
    )


@dataclass(frozen=True, slots=True)
class ThemeTokens:
    main_window_bg: str
    window_start: str
    window_end: str
    text_primary: str
    text_secondary: str
    panel_bg: str
    panel_border: str
    input_bg: str
    input_border: str
    input_focus_border: str
    input_selection_bg: str
    input_selection_text: str
    item_bg: str
    item_border: str
    item_hover_bg: str
    item_hover_border: str
    item_selected_bg: str
    item_selected_border: str
    item_selected_text: str
    tab_list_bg: str
    item_list_bg: str
    primary_button_bg: str
    primary_button_hover_bg: str
    primary_button_text: str
    primary_button_border: str
    secondary_button_bg: str
    secondary_button_border: str
    secondary_button_hover_bg: str
    secondary_button_hover_border: str
    secondary_button_pressed_bg: str
    tool_button_bg: str
    tool_button_border: str
    tool_button_hover_bg: str
    tool_button_hover_border: str
    tool_button_pressed_bg: str
    menu_bg: str
    menu_border: str
    menu_item_bg: str
    menu_item_border: str
    menu_item_selected_bg: str
    menu_item_selected_border: str
    menu_item_pressed_bg: str
    menu_item_pressed_border: str
    menu_item_disabled_text: str
    menu_item_disabled_bg: str
    menu_item_disabled_border: str
    menu_separator: str
    menu_item_text: str
    menu_item_selected_text: str
    focus_ring: str
    dialog_bg: str
    dialog_label_text: str
    splitter_handle_bg: str
    statusbar_bg: str
    statusbar_border: str
    statusbar_text: str
    label_text: str
    scrollbar_track: str
    scrollbar_handle: str
    scrollbar_handle_hover: str
    scrollbar_handle_pressed: str
    base_font_size: int
    show_scrollbar: bool
    is_dark: bool = False
    note_badge_bg_alpha: int = 52
    note_badge_radius: int = 7
    note_badge_padding_x: int = 8
    note_badge_padding_y: int = 3
    glass_strength: GlassStrength = "glass"
    theme_style: ThemeStyle = "eye_green"
    accent_color: AccentColor = "auto"
    accent_bg: str = "#1677c8"
    accent_hover_bg: str = "#248bdc"
    accent_pressed_bg: str = "#0f62aa"
    accent_border: str = "#5ab7ed"
    backdrop_blur: bool = True


def _clamp(value: int) -> int:
    return max(0, min(255, int(value)))


def _parse_hex(color: str, fallback: str) -> tuple[int, int, int]:
    text = (color or "").strip()
    if len(text) == 7 and text.startswith("#"):
        try:
            return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)
        except ValueError:
            pass
    return _parse_hex(fallback, "#f6f7fa") if color != fallback else (246, 247, 250)


def normalize_hex_color(value: str | None, fallback: str) -> str:
    r, g, b = _parse_hex(value or "", fallback)
    return f"#{r:02x}{g:02x}{b:02x}"


def _hex_to_rgb(color: str, fallback: str) -> tuple[int, int, int]:
    return _parse_hex(color, fallback)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = rgb
    return f"#{_clamp(r):02x}{_clamp(g):02x}{_clamp(b):02x}"


def _mix(c1: tuple[int, int, int], c2: tuple[int, int, int], ratio: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, float(ratio)))
    return (
        _clamp(round(c1[0] * (1.0 - t) + c2[0] * t)),
        _clamp(round(c1[1] * (1.0 - t) + c2[1] * t)),
        _clamp(round(c1[2] * (1.0 - t) + c2[2] * t)),
    )


def _lighten(color: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    return _mix(color, (255, 255, 255), amount)


def _darken(color: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    return _mix(color, (0, 0, 0), amount)


def _tone(color: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    if amount >= 0:
        return _darken(color, amount)
    return _lighten(color, abs(amount))


def _luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b


def _contrast_text(background: tuple[int, int, int]) -> str:
    return "#f5f8ff" if _luminance(background) < 145 else "#242a33"


THEME_STYLE_COLORS: dict[ThemeStyle, tuple[str, str, str]] = {
    "simple_white": ("#f6f9ff", "#ffffff", "#8fc1f3"),
    "eye_green": ("#e9f1ea", "#ffffff", "#a9cdb4"),
    "business_blue": ("#e8edf5", "#ffffff", "#b7d0f0"),
    "graphite_night": ("#1d2430", "#27303f", "#32445c"),
    "glacier_blue": ("#edf7ff", "#ffffff", "#a8d8f0"),
    "misty_green": ("#eef6f1", "#ffffff", "#b9d8c8"),
}


def theme_style_colors(style: str) -> tuple[str, str, str]:
    """Preset window/item/selected colors for a theme style."""
    return THEME_STYLE_COLORS[normalize_theme_style(style)]


_ACCENT_COLOR_HEX = {
    "blue": "#1677c8",
    "cyan": "#18a6ad",
    "green": "#4f9d69",
    "orange": "#d97706",
    "purple": "#8b5cf6",
}


def _resolve_accent_color(
    accent_color: AccentColor,
    is_dark_window: bool,
) -> tuple[str, str, str, str]:
    if accent_color == "auto":
        return (
            "#28b7d6" if is_dark_window else "#1677c8",
            "#42c9e4" if is_dark_window else "#248bdc",
            "#1694b5" if is_dark_window else "#0f62aa",
            "#59d4e9" if is_dark_window else "#5ab7ed",
        )
    base = _ACCENT_COLOR_HEX[accent_color]
    rgb = _hex_to_rgb(base, "#1677c8")
    hover = _rgb_to_hex(_lighten(rgb, 0.12 if not is_dark_window else 0.08))
    pressed = _rgb_to_hex(_darken(rgb, 0.18 if not is_dark_window else 0.12))
    border = _rgb_to_hex(_lighten(rgb, 0.24 if not is_dark_window else 0.10))
    return base, hover, pressed, border


def build_theme_tokens_from_appearance(appearance: AppearanceSettings) -> ThemeTokens:
    defaults = default_appearance_settings()
    style = normalize_theme_style(appearance.theme_style)
    glass_strength = normalize_glass_strength(appearance.glass_strength)
    accent_color = normalize_accent_color(appearance.accent_color)
    window_hex = normalize_hex_color(appearance.window_bg, defaults.window_bg)
    item_hex = normalize_hex_color(appearance.item_bg, defaults.item_bg)
    selected_hex = normalize_hex_color(appearance.item_selected_bg, defaults.item_selected_bg)
    font_size = max(10, min(28, int(appearance.font_size)))
    show_scrollbar = bool(appearance.show_scrollbar)

    window_rgb = _hex_to_rgb(window_hex, defaults.window_bg)
    is_dark_window = _luminance(window_rgb) < 145
    item_rgb = _hex_to_rgb(item_hex, defaults.item_bg)
    selected_rgb = _hex_to_rgb(selected_hex, defaults.item_selected_bg)

    accent_bg, accent_hover_bg, accent_pressed_bg, accent_border = _resolve_accent_color(
        accent_color,
        is_dark_window,
    )

    if is_dark_window:
        text_primary = "#e2e9f5"
        text_secondary = "#a8b4c8"
        panel_bg = _rgb_to_hex(_lighten(window_rgb, 0.10))
        panel_border = _rgb_to_hex(_lighten(window_rgb, 0.22))
        input_bg = _rgb_to_hex(_lighten(window_rgb, 0.14))
        input_border = _rgb_to_hex(_lighten(window_rgb, 0.26))
        input_focus = _rgb_to_hex(_lighten(selected_rgb, 0.16))
        selection_bg = _rgb_to_hex(_darken(selected_rgb, 0.10))
        selection_text = "#f5f8ff"
        disabled_bg = _rgb_to_hex(_lighten(window_rgb, 0.08))
        disabled_border = _rgb_to_hex(_lighten(window_rgb, 0.18))
        menu_bg = _rgb_to_hex(_lighten(window_rgb, 0.12))
        menu_item_bg = _rgb_to_hex(_lighten(window_rgb, 0.16))
        scrollbar_track = _rgb_to_hex(_lighten(window_rgb, 0.20))
        scrollbar_handle = _rgb_to_hex(_lighten(window_rgb, 0.36))
        scrollbar_handle_hover = _rgb_to_hex(_lighten(window_rgb, 0.46))
        scrollbar_handle_pressed = _rgb_to_hex(_lighten(window_rgb, 0.56))
    else:
        text_primary = "#1f2937"
        text_secondary = "#7b8493"
        panel_bg = _rgb_to_hex(_lighten(window_rgb, 0.04))
        panel_border = _rgb_to_hex(_lighten(window_rgb, 0.16))
        input_bg = _rgb_to_hex(_lighten(window_rgb, 0.07))
        input_border = _rgb_to_hex(_lighten(window_rgb, 0.20))
        input_focus = accent_bg
        selection_bg = _rgb_to_hex(_darken(selected_rgb, 0.08))
        selection_text = _contrast_text(_hex_to_rgb(selection_bg, selected_hex))
        disabled_bg = _rgb_to_hex(_lighten(window_rgb, 0.03))
        disabled_border = _rgb_to_hex(_lighten(window_rgb, 0.14))
        menu_bg = _rgb_to_hex(_lighten(window_rgb, 0.06))
        menu_item_bg = _rgb_to_hex(_lighten(window_rgb, 0.06))
        scrollbar_track = _rgb_to_hex(_lighten(window_rgb, 0.10))
        scrollbar_handle = _rgb_to_hex(_lighten(window_rgb, 0.26))
        scrollbar_handle_hover = _rgb_to_hex(_lighten(window_rgb, 0.36))
        scrollbar_handle_pressed = _rgb_to_hex(_lighten(window_rgb, 0.46))

    item_selected_text = _contrast_text(selected_rgb)
    primary_button_bg = _rgb_to_hex(_darken(selected_rgb, 0.18))
    primary_button_hover_bg = _rgb_to_hex(_darken(selected_rgb, 0.25))
    primary_button_border = _rgb_to_hex(_darken(selected_rgb, 0.32))
    primary_button_text = _contrast_text(_hex_to_rgb(primary_button_bg, "#4b76bb"))

    secondary_bg = input_bg
    secondary_border = _rgb_to_hex(_tone(window_rgb, 0.18 if not is_dark_window else -0.24))
    secondary_hover_bg = _rgb_to_hex(_lighten(_hex_to_rgb(secondary_bg, input_bg), 0.03))
    secondary_hover_border = _rgb_to_hex(_darken(selected_rgb, 0.20))
    secondary_pressed_bg = _rgb_to_hex(_darken(_hex_to_rgb(secondary_bg, input_bg), 0.06))

    menu_item_selected_bg = selected_hex
    menu_item_selected_border = _rgb_to_hex(_darken(selected_rgb, 0.24))
    menu_item_pressed_bg = _rgb_to_hex(_darken(selected_rgb, 0.08))
    menu_item_pressed_border = _rgb_to_hex(_darken(selected_rgb, 0.30))
    menu_item_selected_text = _contrast_text(selected_rgb)

    return ThemeTokens(
        main_window_bg=window_hex,
        window_start=window_hex,
        window_end=window_hex,
        text_primary=text_primary,
        text_secondary=text_secondary,
        panel_bg=panel_bg,
        panel_border=panel_border,
        input_bg=input_bg,
        input_border=input_border,
        input_focus_border=input_focus,
        input_selection_bg=selection_bg,
        input_selection_text=selection_text,
        item_bg=item_hex,
        item_border="#e8edf4" if not is_dark_window else _rgb_to_hex(_tone(item_rgb, -0.18)),
        item_hover_bg=item_hex,
        item_hover_border="#dbe7f3" if not is_dark_window else _rgb_to_hex(_tone(item_rgb, -0.30)),
        item_selected_bg=selected_hex,
        item_selected_border=accent_border if not is_dark_window else _rgb_to_hex(_darken(selected_rgb, 0.24)),
        item_selected_text=item_selected_text,
        tab_list_bg=panel_bg,
        item_list_bg=panel_bg,
        primary_button_bg=primary_button_bg,
        primary_button_hover_bg=primary_button_hover_bg,
        primary_button_text=primary_button_text,
        primary_button_border=primary_button_border,
        secondary_button_bg=secondary_bg,
        secondary_button_border=secondary_border,
        secondary_button_hover_bg=secondary_hover_bg,
        secondary_button_hover_border=secondary_hover_border,
        secondary_button_pressed_bg=secondary_pressed_bg,
        tool_button_bg=secondary_bg,
        tool_button_border=secondary_border,
        tool_button_hover_bg=secondary_hover_bg,
        tool_button_hover_border=secondary_hover_border,
        tool_button_pressed_bg=secondary_pressed_bg,
        menu_bg=menu_bg,
        menu_border=_rgb_to_hex(_tone(window_rgb, 0.16 if not is_dark_window else -0.28)),
        menu_item_bg=menu_item_bg,
        menu_item_border=menu_item_bg,
        menu_item_selected_bg=menu_item_selected_bg,
        menu_item_selected_border=menu_item_selected_border,
        menu_item_pressed_bg=menu_item_pressed_bg,
        menu_item_pressed_border=menu_item_pressed_border,
        menu_item_disabled_text=_rgb_to_hex(_tone(window_rgb, 0.40 if not is_dark_window else -0.50)),
        menu_item_disabled_bg=disabled_bg,
        menu_item_disabled_border=disabled_border,
        menu_separator=_rgb_to_hex(_tone(window_rgb, 0.12 if not is_dark_window else -0.22)),
        menu_item_text=text_primary,
        menu_item_selected_text=menu_item_selected_text,
        focus_ring=input_focus,
        dialog_bg=panel_bg,
        dialog_label_text=text_primary,
        splitter_handle_bg=_rgb_to_hex(_tone(window_rgb, 0.12 if not is_dark_window else -0.20)),
        statusbar_bg=panel_bg,
        statusbar_border=_rgb_to_hex(_tone(window_rgb, 0.12 if not is_dark_window else -0.20)),
        statusbar_text=text_secondary,
        label_text=text_primary,
        scrollbar_track=scrollbar_track,
        scrollbar_handle=scrollbar_handle,
        scrollbar_handle_hover=scrollbar_handle_hover,
        scrollbar_handle_pressed=scrollbar_handle_pressed,
        base_font_size=font_size,
        show_scrollbar=show_scrollbar,
        is_dark=is_dark_window,
        note_badge_bg_alpha=34 if is_dark_window else 52,
        note_badge_radius=7,
        note_badge_padding_x=8,
        note_badge_padding_y=3,
        glass_strength=glass_strength,
        theme_style=style,
        accent_color=accent_color,
        accent_bg=accent_bg,
        accent_hover_bg=accent_hover_bg,
        accent_pressed_bg=accent_pressed_bg,
        accent_border=accent_border,
        backdrop_blur=bool(getattr(appearance, "backdrop_blur", True)),
    )



def default_light_business_theme() -> ThemeTokens:
    # Backward-compatible alias.
    return build_theme_tokens_from_appearance(default_appearance_settings())


def build_theme_tokens(_theme_mode: str = "") -> ThemeTokens:
    # Backward-compatible alias. Theme mode has been replaced by DIY appearance.
    return build_theme_tokens_from_appearance(default_appearance_settings())


_LATEST_TOKENS: ThemeTokens | None = None


def current_theme_tokens() -> ThemeTokens:
    """Most recent tokens passed to build_app_stylesheet (theme-aware painting)."""
    return _LATEST_TOKENS or default_light_business_theme()


def build_app_stylesheet(tokens: ThemeTokens) -> str:
    global _LATEST_TOKENS
    _LATEST_TOKENS = tokens
    return _build_app_stylesheet_cached(tokens)


@lru_cache(maxsize=8)
def _build_app_stylesheet_cached(tokens: ThemeTokens) -> str:
    scroll_v_size = "8px" if tokens.show_scrollbar else "0px"
    scroll_h_size = "8px" if tokens.show_scrollbar else "0px"
    handle_v_min = "32px" if tokens.show_scrollbar else "0px"
    handle_h_min = "32px" if tokens.show_scrollbar else "0px"
    accent_bg = tokens.accent_bg
    accent_hover_bg = tokens.accent_hover_bg
    accent_pressed_bg = tokens.accent_pressed_bg
    accent_border = tokens.accent_border
    # 液态玻璃按钮：顶部受光略亮，向下回到本色，形成一层薄玻璃的厚度。
    accent_top = _rgb_to_hex(_lighten(_hex_to_rgb(accent_bg, "#2f7cd6"), 0.18))
    accent_hover_top = _rgb_to_hex(
        _lighten(_hex_to_rgb(accent_hover_bg, accent_bg), 0.16)
    )
    secondary_top = _rgb_to_hex(
        _lighten(_hex_to_rgb(tokens.secondary_button_bg, "#ffffff"), 0.10)
    )
    secondary_hover_top = _rgb_to_hex(
        _lighten(_hex_to_rgb(tokens.secondary_button_hover_bg, "#ffffff"), 0.10)
    )
    if tokens.glass_strength == "standard":
        left_alpha = 222 if tokens.is_dark else 228
        nav_alpha = 190 if tokens.is_dark else 178
        row_alpha = 24 if tokens.is_dark else 176
        footer_alpha = 186 if tokens.is_dark else 174
        item_alpha = 186 if tokens.is_dark else 176
        window_alpha = 238
    elif tokens.glass_strength == "glass":
        left_alpha = 184 if tokens.is_dark else 184
        nav_alpha = 132 if tokens.is_dark else 96
        row_alpha = 12 if tokens.is_dark else 104
        footer_alpha = 128 if tokens.is_dark else 110
        item_alpha = 158 if tokens.is_dark else 128
        window_alpha = 206
    else:
        left_alpha = 160 if tokens.is_dark else 150
        nav_alpha = 92 if tokens.is_dark else 72
        row_alpha = 8 if tokens.is_dark else 62
        footer_alpha = 92 if tokens.is_dark else 78
        item_alpha = 132 if tokens.is_dark else 96
        window_alpha = 168
    blur_on = bool(tokens.backdrop_blur) and tokens.glass_strength == "transparent"
    if blur_on:
        # 通透 + 模糊：窗口底色压到很低，颜色主要由 acrylic 染色提供。
        window_alpha = 26
    wr, wg, wb = _hex_to_rgb(tokens.window_start, tokens.main_window_bg)
    er, eg, eb = _hex_to_rgb(tokens.window_end, tokens.main_window_bg)
    br, bg, bb = _hex_to_rgb(tokens.main_window_bg, tokens.main_window_bg)
    window_start_rgba = f"rgba({wr}, {wg}, {wb}, {window_alpha})"
    window_end_rgba = f"rgba({er}, {eg}, {eb}, {window_alpha})"
    window_base_rgba = f"rgba({br}, {bg}, {bb}, {window_alpha})"
    left_panel_bg = f"rgba(15, 27, 48, {left_alpha})" if tokens.is_dark else f"rgba(246, 250, 255, {left_alpha})"
    nav_bg = f"rgba(12, 24, 44, {nav_alpha})" if tokens.is_dark else f"rgba(232, 242, 252, {nav_alpha})"
    footer_bg = f"rgba(12, 24, 44, {footer_alpha})" if tokens.is_dark else f"rgba(232, 242, 252, {footer_alpha})"
    row_bg = f"rgba(255, 255, 255, {row_alpha})"
    search_bg = f"rgba(255, 255, 255, {item_alpha})"
    search_hover_bg = f"rgba(255, 255, 255, {item_alpha + 18})"
    search_focus_bg = f"rgba(255, 255, 255, {item_alpha + 32})"
    if tokens.is_dark:
        tab_hover_bg = "rgba(255, 255, 255, 26)"
        tab_selected_top = "rgba(89, 212, 233, 64)"
        tab_selected_bottom = "rgba(40, 183, 214, 34)"
        tab_selected_border = "rgba(89, 212, 233, 138)"
        nav_hover_bg = "rgba(255, 255, 255, 22)"
        row_border = "rgba(255, 255, 255, 28)"
        toolbar_hover_bg = "rgba(255, 255, 255, 34)"
        toolbar_pressed_bg = "rgba(40, 183, 214, 54)"
    else:
        tab_hover_bg = "rgba(15, 23, 42, 14)"
        tab_selected_top = "rgba(22, 119, 200, 32)"
        tab_selected_bottom = "rgba(22, 119, 200, 12)"
        tab_selected_border = "rgba(22, 119, 200, 72)"
        nav_hover_bg = "rgba(15, 23, 42, 12)"
        row_border = "rgba(83, 126, 166, 56)"
        toolbar_hover_bg = "rgba(255, 255, 255, 142)"
        toolbar_pressed_bg = "rgba(22, 119, 200, 40)"

    return f"""
        QMainWindow {{
            background: transparent;
        }}
        QWidget#rootGlass {{
            background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1,
                stop: 0 {window_start_rgba}, stop: 0.52 {window_end_rgba}, stop: 1 {window_base_rgba});
            border: 1px solid {tokens.panel_border};
        }}
        QWidget {{
            background: transparent;
            color: {tokens.text_primary};
            font-size: {tokens.base_font_size}px;
        }}
        QDialog, QMessageBox, QInputDialog {{
            background: {tokens.dialog_bg};
            color: {tokens.text_primary};
            border: 1px solid {tokens.panel_border};
        }}
        QDialog[glassDialog="true"] {{
            background: transparent;
            border: none;
        }}
        QWidget#glassDialogRoot {{
            background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1,
                stop: 0 {window_start_rgba}, stop: 0.52 {window_end_rgba}, stop: 1 {window_base_rgba});
            border: 1px solid {tokens.panel_border};
        }}
        QDialog QLabel, QMessageBox QLabel, QInputDialog QLabel {{
            background: transparent;
            color: {tokens.dialog_label_text};
        }}
        QDialog QTextEdit,
        QDialog QListWidget,
        QDialog QLineEdit,
        QDialog QKeySequenceEdit,
        QDialog QComboBox {{
            background: {tokens.input_bg};
            border: 1px solid {tokens.input_border};
            border-radius: 6px;
            color: {tokens.text_primary};
            selection-background-color: {tokens.input_selection_bg};
            selection-color: {tokens.input_selection_text};
        }}
        QDialog QTextEdit:focus,
        QDialog QLineEdit:focus,
        QDialog QKeySequenceEdit:focus,
        QDialog QComboBox:focus {{
            border: 1px solid {tokens.input_focus_border};
        }}
        QComboBox {{
            background: {tokens.input_bg};
            border: 1px solid {tokens.input_border};
            border-radius: 6px;
            color: {tokens.text_primary};
            padding: 4px 26px 4px 8px;
            min-height: 22px;
        }}
        QComboBox:hover {{
            background: {tokens.input_bg};
            border-color: {tokens.item_hover_border};
        }}
        QComboBox:on {{
            background: {tokens.item_selected_bg};
            border-color: {tokens.input_focus_border};
            color: {tokens.item_selected_text};
        }}
        QComboBox::drop-down {{
            subcontrol-origin: padding;
            subcontrol-position: top right;
            width: 20px;
            border-left: 1px solid {tokens.input_border};
            background: {tokens.input_bg};
            border-top-right-radius: 5px;
            border-bottom-right-radius: 5px;
        }}
        QComboBox QAbstractItemView {{
            background: {tokens.menu_bg};
            color: {tokens.text_primary};
            border: 1px solid {tokens.menu_border};
            border-radius: 6px;
            padding: 3px;
            outline: 0;
            selection-background-color: {tokens.menu_item_selected_bg};
            selection-color: {tokens.menu_item_selected_text};
        }}
        QComboBox QAbstractItemView::item {{
            min-height: 20px;
            padding: 5px 7px;
            margin: 1px 0;
            border-radius: 8px;
            background: {tokens.menu_item_bg};
            color: {tokens.menu_item_text};
        }}
        QComboBox QAbstractItemView::item:hover {{
            background: {tokens.menu_item_selected_bg};
            border: 1px solid {tokens.menu_item_selected_border};
            color: {tokens.menu_item_selected_text};
        }}
        QComboBox QAbstractItemView::item:selected {{
            background: {tokens.menu_item_selected_bg};
            border: 1px solid {tokens.menu_item_selected_border};
            color: {tokens.menu_item_selected_text};
        }}
        QWidget#leftPanel {{
            background: {left_panel_bg};
            border: 1px solid rgba(255, 255, 255, 42);
            border-radius: 18px;
        }}
        QWidget#rightPanel {{
            background: rgba(255, 255, 255, 24);
            border: 1px solid rgba(255, 255, 255, 48);
            border-radius: 18px;
        }}
        QListWidget, QTextEdit {{
            background: {tokens.input_bg};
            border: 1px solid {tokens.input_border};
            border-radius: 6px;
            padding: 3px;
        }}
        QListWidget:focus {{
            outline: none;
        }}
        QListWidget::item:focus {{
            outline: none;
        }}
        QListWidget::item {{
            margin: 1px 0;
            padding: 5px 7px;
            border-radius: 8px;
            background: {tokens.item_bg};
            border: 1px solid {tokens.item_border};
        }}
        QListWidget::item:hover {{
            background: {tokens.item_bg};
            border: 1px solid {tokens.item_hover_border};
        }}
        QListWidget::item:selected {{
            background: {tokens.item_selected_bg};
            color: {tokens.item_selected_text};
            border: 1px solid {tokens.item_selected_border};
        }}
        QAbstractItemView::item:selected {{
            background: {tokens.item_selected_bg};
            color: {tokens.item_selected_text};
            border: 1px solid {tokens.item_selected_border};
        }}
        QListWidget#tabList {{
            background: transparent;
            border: none;
            padding: 4px 8px 4px 2px;
            outline: none;
        }}
        QListWidget#tabList::item {{
            margin: 2px 6px 2px 0;
            padding: 8px 10px;
            min-height: 22px;
            border-radius: 10px;
            background: transparent;
            border: 1px solid transparent;
            color: {tokens.text_primary};
        }}
        QListWidget#tabList::item:hover {{
            background: {tab_hover_bg};
            border: 1px solid {tokens.item_hover_border};
        }}
        QListWidget#tabList::item:selected {{
            background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                stop: 0 {tab_selected_top}, stop: 1 {tab_selected_bottom});
            border: 1px solid {tab_selected_border};
            color: {tokens.text_primary};
        }}
        QListWidget#itemList {{
            background: transparent;
            border: none;
            padding: 12px 16px 16px 16px;
            outline: none;
        }}
        QListWidget#itemList::item {{
            margin: 6px 2px;
            padding: 0px;
            border-radius: 10px;
            background: transparent;
            border: none;
        }}
        QListWidget#itemList::item:hover,
        QListWidget#itemList::item:selected,
        QListWidget#itemList::item:focus {{
            background: transparent;
            border: none;
        }}
        QLineEdit, QTextEdit, QKeySequenceEdit {{
            background: {tokens.input_bg};
            color: {tokens.text_primary};
            border: 1px solid {tokens.input_border};
            border-radius: 6px;
            selection-background-color: {tokens.input_selection_bg};
            selection-color: {tokens.input_selection_text};
        }}
        QLineEdit, QTextEdit, QKeySequenceEdit {{
            min-height: 24px;
        }}
        QLineEdit:focus, QTextEdit:focus, QKeySequenceEdit:focus {{
            border: 1px solid {tokens.input_focus_border};
        }}
        QKeySequenceEdit[invalid="true"] {{
            border: 1px solid #d0534b;
            background: rgba(209, 83, 75, 20);
        }}
        QSpinBox, QDoubleSpinBox {{
            background: {tokens.input_bg};
            color: {tokens.text_primary};
            border: 1px solid {tokens.input_border};
            border-radius: 6px;
            min-height: 22px;
            padding: 2px 6px;
            selection-background-color: {tokens.input_selection_bg};
            selection-color: {tokens.input_selection_text};
        }}
        QSpinBox:focus, QDoubleSpinBox:focus {{
            border: 1px solid {tokens.input_focus_border};
        }}
        QSpinBox:disabled, QDoubleSpinBox:disabled {{
            background: {tokens.input_bg};
            color: {tokens.text_secondary};
            border-color: {tokens.input_border};
        }}
        QPushButton {{
            background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                stop: 0 {secondary_top},
                stop: 0.55 {tokens.secondary_button_bg},
                stop: 1 {tokens.secondary_button_bg});
            border: 1px solid {tokens.secondary_button_border};
            border-radius: 7px;
            min-height: 26px;
            padding: 3px 12px;
        }}
        QPushButton:hover {{
            background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                stop: 0 {secondary_hover_top},
                stop: 0.6 {tokens.secondary_button_hover_bg},
                stop: 1 {tokens.secondary_button_hover_bg});
            border-color: {tokens.secondary_button_hover_border};
        }}
        QPushButton:pressed {{
            background: {tokens.secondary_button_pressed_bg};
            padding: 5px 12px 1px 12px;
        }}
        QPushButton#primaryButton {{
            background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                stop: 0 {accent_top}, stop: 0.52 {accent_bg}, stop: 1 {accent_bg});
            color: #ffffff;
            border: 1px solid {accent_border};
            font-weight: 600;
            min-height: 26px;
            padding: 3px 14px;
        }}
        QPushButton#primaryButton:hover {{
            background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                stop: 0 {accent_hover_top},
                stop: 0.55 {accent_hover_bg},
                stop: 1 {accent_hover_bg});
        }}
        QPushButton#primaryButton:pressed {{
            background: {accent_pressed_bg};
            padding: 5px 14px 1px 14px;
        }}
        QPushButton#dangerButton {{
            background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                stop: 0 #e58a82, stop: 0.52 #d0534b, stop: 1 #d0534b);
            color: #ffffff;
            border: 1px solid #e07068;
            font-weight: 600;
            min-height: 26px;
            padding: 3px 14px;
        }}
        QPushButton#dangerButton:hover {{
            background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                stop: 0 #ec9a93, stop: 0.55 #dd6259, stop: 1 #dd6259);
        }}
        QPushButton#dangerButton:pressed {{
            background: #b8433c;
            padding: 5px 14px 1px 14px;
        }}
        QPushButton#updateButton {{
            background: {accent_bg};
            color: #ffffff;
            border: 1px solid {accent_border};
            border-radius: 18px;
            padding: 0 14px;
            font-size: {max(10, tokens.base_font_size - 1)}px;
            font-weight: 600;
        }}
        QPushButton#updateButton:hover {{
            background: {accent_hover_bg};
        }}
        QPushButton#updateButton:pressed {{
            background: {accent_pressed_bg};
        }}
        QPushButton#updateButton[updateState="downloading"] {{
            background: {tokens.secondary_button_bg};
            color: {tokens.text_primary};
            border: 1px solid {accent_border};
        }}
        QPushButton#updateButton[updateState="downloading"]:hover {{
            background: {tokens.secondary_button_hover_bg};
        }}
        QPushButton#updateButton[updateState="error"] {{
            background: rgba(209, 83, 75, 42);
            color: #d0534b;
            border: 1px solid rgba(209, 83, 75, 150);
        }}
        QPushButton#updateButton[updateState="error"]:hover {{
            background: rgba(209, 83, 75, 66);
        }}
        QLineEdit#globalSearchInput {{
            min-height: 34px;
            padding: 0 14px;
            border-radius: 18px;
            background: {search_bg};
            border: 1px solid rgba(255, 255, 255, 150);
            color: {tokens.text_primary};
        }}
        QLineEdit#globalSearchInput:hover {{
            background: {search_hover_bg};
            border-color: rgba(255, 255, 255, 190);
        }}
        QLineEdit#globalSearchInput:focus {{
            background: {search_focus_bg};
            border: 1px solid {accent_border};
        }}
        QToolButton {{
            background: rgba(255, 255, 255, 72);
            border: 1px solid rgba(255, 255, 255, 120);
            border-radius: 12px;
            padding: 3px 6px;
        }}
        QToolButton:hover {{
            background: rgba(255, 255, 255, 132);
            border-color: {accent_border};
        }}
        QToolButton:pressed {{
            background: rgba(22, 119, 200, 80);
            padding: 4px 6px 2px 6px;
        }}
        QFrame#inlineEditorFrame {{
            background: rgba(255, 255, 255, 42);
            border: 1px solid rgba(255, 255, 255, 80);
            border-radius: 14px;
        }}
        QToolButton#settingsButton::menu-indicator {{
            width: 0px;
            image: none;
            subcontrol-origin: padding;
            subcontrol-position: top right;
        }}
        QLabel {{
            color: {tokens.label_text};
        }}
        QLabel#sidebarSectionLabel {{
            color: {tokens.text_secondary};
            font-size: {max(10, tokens.base_font_size - 2)}px;
            font-weight: 600;
            padding: 8px 2px 0px 2px;
        }}
        QLabel#subtleHint {{
            color: {tokens.text_secondary};
        }}
        QSplitter::handle {{
            background: transparent;
            width: 8px;
        }}
        QSplitter::handle:hover {{
            background: rgba(56, 167, 220, 36);
        }}
        QStatusBar {{
            background: {tokens.statusbar_bg};
            border-top: 1px solid {tokens.statusbar_border};
            color: {tokens.statusbar_text};
        }}

        QListWidget#settingsNav {{
            background: {nav_bg};
            border: none;
            border-right: 1px solid {tokens.panel_border};
            border-radius: 0px;
            padding: 10px 6px;
            outline: none;
        }}
        QListWidget#settingsNav::item {{
            padding: 7px 10px;
            margin: 1px 2px;
            border-radius: 5px;
            background: transparent;
            border: 1px solid transparent;
            color: {tokens.text_primary};
        }}
        QListWidget#settingsNav::item:hover {{
            background: {nav_hover_bg};
            border: 1px solid transparent;
        }}
        QListWidget#settingsNav::item:selected {{
            background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                stop: 0 {tab_selected_top}, stop: 1 {tab_selected_bottom});
            border: 1px solid {tab_selected_border};
            border-left: 3px solid {accent_bg};
            color: {tokens.text_primary};
        }}
        QStackedWidget#settingsPages,
        QScrollArea#settingsScroll,
        QWidget#settingsScrollViewport {{
            background: transparent;
            border: none;
        }}
        QLabel#settingsPageTitle {{
            color: {tokens.text_primary};
            font-size: {tokens.base_font_size + 6}px;
            font-weight: 600;
            padding-bottom: 2px;
        }}
        QLabel#settingsPageSubtitle {{
            color: {tokens.text_secondary};
            font-size: {max(10, tokens.base_font_size - 1)}px;
        }}
        QLabel#settingSectionTitle {{
            color: {tokens.text_secondary};
            font-size: {max(10, tokens.base_font_size - 1)}px;
            font-weight: 600;
            padding: 6px 2px 2px 2px;
        }}
        QFrame#settingsSectionCard {{
            background: {row_bg};
            border: 1px solid {row_border};
            border-radius: 8px;
        }}
        QFrame#settingRow {{
            background: transparent;
            border: none;
            border-radius: 7px;
        }}
        QFrame#settingRow:hover {{
            background: {nav_hover_bg};
        }}
        QFrame#shortcutGridCell {{
            background: transparent;
            border: none;
            border-radius: 7px;
        }}
        QFrame#shortcutGridCell:hover {{
            background: {nav_hover_bg};
        }}
        QFrame#shortcutGridVerticalSeparator {{
            background: {tokens.panel_border};
            border: none;
        }}
        QFrame#settingRowSeparator {{
            background: {tokens.panel_border};
            border: none;
            margin-left: 14px;
            margin-right: 14px;
        }}
        QLabel#settingRowTitle {{
            color: {tokens.text_primary};
        }}
        QLabel#settingRowDescription {{
            color: {tokens.text_secondary};
            font-size: {max(10, tokens.base_font_size - 2)}px;
        }}
        QWidget#settingsFooter {{
            background: {footer_bg};
            border-top: 1px solid {tokens.panel_border};
        }}
        QLabel#settingsApplyStatus {{
            color: {tokens.text_secondary};
        }}
        QLabel#hotkeyValidationLabel {{
            color: #c2413d;
            font-size: {max(10, tokens.base_font_size - 2)}px;
            padding: 0 2px;
        }}
        QLabel#aboutAppName {{
            font-size: 20px;
            font-weight: 600;
        }}
        QLabel#aboutLatestVersion {{
            color: {tokens.text_secondary};
        }}
        QLabel#dialogErrorLabel {{
            color: #c2413d;
            min-height: 18px;
        }}
        QLabel#messageDialogBody {{
            color: {tokens.text_primary};
        }}
        QLabel#shortcutKeyLabel {{
            color: {tokens.text_primary};
            background: {tokens.input_bg};
            border: 1px solid {tokens.input_border};
            border-radius: 6px;
            padding: 2px 10px;
        }}
        QWidget#toast {{
            background: {tokens.menu_bg};
            border: 1px solid {tokens.panel_border};
            border-radius: 10px;
        }}
        QLabel#toastText {{
            color: {tokens.text_primary};
            font-size: {tokens.base_font_size}px;
        }}
        QWidget#toolbarButtonGroup {{
            background: {search_bg};
            border: 1px solid rgba(255, 255, 255, 150);
            border-radius: 18px;
        }}
        QFrame#toolbarButtonSeparator {{
            background: {row_border};
            border: none;
        }}
        QToolButton#captureToggleButton,
        QToolButton#addItemButton,
        QToolButton#settingsButton {{
            background: transparent;
            border: 1px solid transparent;
            border-radius: 16px;
            padding: 0px;
        }}
        QToolButton#captureToggleButton:hover,
        QToolButton#addItemButton:hover,
        QToolButton#settingsButton:hover {{
            background: {toolbar_hover_bg};
            border-color: transparent;
        }}
        QToolButton#captureToggleButton:pressed,
        QToolButton#addItemButton:pressed,
        QToolButton#settingsButton:pressed {{
            background: {toolbar_pressed_bg};
        }}
        QToolButton#captureToggleButton[paused="true"] {{
            background: rgba(209, 83, 75, 36);
        }}
        QToolButton#captureToggleButton[paused="true"]:hover {{
            background: rgba(209, 83, 75, 60);
        }}
        QLabel#captureStatusDot {{
            background: #4f9d69;
            border: 1px solid rgba(255, 255, 255, 180);
            border-radius: 3px;
        }}
        QLabel#captureStatusDot[paused="true"] {{
            background: #d0534b;
        }}
        QWidget#titleBar {{
            background: transparent;
        }}
        QLabel#titleBarTitle {{
            color: {tokens.text_primary};
            font-weight: 600;
        }}
        QToolButton#titleBarButton, QToolButton#titleBarCloseButton {{
            background: transparent;
            border: none;
            border-radius: 6px;
            padding: 0px;
        }}
        QToolButton#titleBarButton:hover {{
            background: {nav_hover_bg};
        }}
        QToolButton#titleBarCloseButton:hover {{
            background: rgba(209, 83, 75, 210);
        }}
        QPushButton#colorPickButton {{
            text-align: left;
            padding: 5px 12px 5px 8px;
            min-width: 96px;
        }}

        QScrollBar:vertical {{
            background: {tokens.scrollbar_track};
            width: {scroll_v_size};
            margin: 4px 2px 4px 2px;
            border: none;
            border-radius: 4px;
        }}
        QScrollBar::handle:vertical {{
            background: {tokens.scrollbar_handle};
            min-height: {handle_v_min};
            border-radius: 4px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: {tokens.scrollbar_handle_hover};
        }}
        QScrollBar::handle:vertical:pressed {{
            background: {tokens.scrollbar_handle_pressed};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
            background: transparent;
            border: none;
        }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
            background: transparent;
        }}

        QScrollBar:horizontal {{
            background: {tokens.scrollbar_track};
            height: {scroll_h_size};
            margin: 2px 4px 2px 4px;
            border: none;
            border-radius: 4px;
        }}
        QScrollBar::handle:horizontal {{
            background: {tokens.scrollbar_handle};
            min-width: {handle_h_min};
            border-radius: 4px;
        }}
        QScrollBar::handle:horizontal:hover {{
            background: {tokens.scrollbar_handle_hover};
        }}
        QScrollBar::handle:horizontal:pressed {{
            background: {tokens.scrollbar_handle_pressed};
        }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
            width: 0px;
            background: transparent;
            border: none;
        }}
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
            background: transparent;
        }}
    """


@lru_cache(maxsize=8)
def build_menu_stylesheet(tokens: ThemeTokens) -> str:
    return f"""
        QMenu#glassMenu {{
            background: {tokens.menu_bg};
            border: 1px solid {tokens.menu_border};
            border-radius: 8px;
            padding: 6px;
        }}
        QMenu#glassMenu::item {{
            margin: 1px 0;
            padding: 6px 10px;
            border-radius: 6px;
            color: {tokens.menu_item_text};
            background: {tokens.menu_item_bg};
            border: 1px solid {tokens.menu_item_border};
        }}
        QMenu#glassMenu::item:selected {{
            background: {tokens.menu_item_selected_bg};
            border: 1px solid {tokens.menu_item_selected_border};
            color: {tokens.menu_item_selected_text};
        }}
        QMenu#glassMenu::item:pressed {{
            background: {tokens.menu_item_pressed_bg};
            border: 1px solid {tokens.menu_item_pressed_border};
        }}
        QMenu#glassMenu::item:disabled {{
            color: {tokens.menu_item_disabled_text};
            background: {tokens.menu_item_disabled_bg};
            border: 1px solid {tokens.menu_item_disabled_border};
        }}
        QMenu#glassMenu::separator {{
            height: 1px;
            margin: 6px 8px;
            background: {tokens.menu_separator};
        }}
    """


def build_glass_menu_stylesheet(tokens: ThemeTokens) -> str:
    # Backward-compatible alias.
    return build_menu_stylesheet(tokens)
