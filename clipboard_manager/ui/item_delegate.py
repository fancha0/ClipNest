from __future__ import annotations

import re

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QStyledItemDelegate, QStyle, QStyleOptionViewItem

from .theme import ThemeTokens, default_light_business_theme


# 主题色字符串 -> QColor，渲染热路径上避免反复跑正则
_TOKEN_COLOR_CACHE: dict[tuple[str, int], QColor] = {}


class ClipItemDelegate(QStyledItemDelegate):
    # Pinned cards get a clean accent tint (blend, not lighter()) plus an accent border.
    _PINNED_TINT_RATIO = 0.16
    _PINNED_BORDER_RATIO = 0.55

    # Fixed accent color per content type so users can scan by color at a glance.
    # (light_hex, dark_hex)
    _TYPE_COLORS: dict[str, tuple[str, str]] = {
        "text": ("#6b7686", "#9aa7ba"),
        "url": ("#2f6fd6", "#6da3f0"),
        "image": ("#2e8b57", "#5cbf8a"),
        "files": ("#d07a2a", "#e8a45c"),
        "html": ("#7a4fd0", "#a98ae8"),
        "rich": ("#12909c", "#54c2ce"),
        "bundle": ("#4f5fd0", "#8f9ae8"),
        "raw_snapshot": ("#5a6572", "#8b95a3"),
        "special": ("#b2543a", "#e08a6e"),
    }

    def __init__(
        self,
        note_role: int,
        content_role: int,
        has_note_role: int,
        secondary_role: int,
        type_label_role: int,
        pinned_role: int,
        pinned_color: str,
        note_color: str,
        note_font_size: int,
        tokens: ThemeTokens | None = None,
        type_role: int = 0,
        show_number_hints: bool = True,
        item_id_role: int = 0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._note_role = int(note_role)
        self._content_role = int(content_role)
        self._has_note_role = int(has_note_role)
        self._secondary_role = int(secondary_role)
        self._type_label_role = int(type_label_role)
        self._pinned_role = int(pinned_role)
        self._type_role = int(type_role) if type_role else 0
        self._item_id_role = int(item_id_role) if item_id_role else 0
        self._reorder_highlight_item_id: int | None = None
        self._show_number_hints = bool(show_number_hints)
        self._pinned_color = self._normalized_color(pinned_color, "#1fb8cb")
        self._note_color = QColor(note_color)
        self._note_font_size = int(note_font_size)
        self._tokens = tokens or default_light_business_theme()
        self._antialias_enabled = True
        self._show_item_type = True

    def set_note_style(self, note_color: str, note_font_size: int) -> None:
        self._note_color = QColor(note_color)
        self._note_font_size = int(note_font_size)

    def set_pinned_color(self, color_hex: str) -> None:
        self._pinned_color = self._normalized_color(color_hex, "#1fb8cb")

    def set_theme_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens or default_light_business_theme()

    def set_reorder_highlight_item(self, item_id: int | None) -> None:
        self._reorder_highlight_item_id = int(item_id) if item_id is not None else None

    def set_antialias_enabled(self, enabled: bool) -> None:
        self._antialias_enabled = bool(enabled)

    def set_show_item_type(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._show_item_type:
            return
        self._show_item_type = enabled
        parent = self.parent()
        viewport = getattr(parent, "viewport", None)
        if callable(viewport):
            viewport().update()

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        base = super().sizeHint(option, index)
        has_note = bool(index.data(self._has_note_role)) and bool(
            str(index.data(self._note_role) or "").strip()
        )
        main_height = QFontMetrics(option.font).height()
        if has_note:
            note_font = QFont(option.font)
            note_font.setPointSize(self._note_font_size)
            note_height = QFontMetrics(note_font).height()
            main_height = max(
                main_height,
                note_height + self._tokens.note_badge_padding_y * 2,
            )

        secondary_font = QFont(option.font)
        secondary_font.setPointSize(max(9, secondary_font.pointSize() - 1))
        secondary_height = max(20, QFontMetrics(secondary_font).height())
        card_height = 28 + main_height + 3 + secondary_height
        return QSize(base.width(), max(76, base.height(), card_height))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        opt.text = ""
        opt.icon = QIcon()

        painter.setRenderHint(QPainter.RenderHint.Antialiasing, self._antialias_enabled)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, self._antialias_enabled)
        painter.save()
        painter.setClipRect(option.rect)

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        pinned = bool(index.data(self._pinned_role))
        reorder_highlighted = (
            self._reorder_highlight_item_id is not None
            and self._item_id_role > 0
            and index.data(self._item_id_role) == self._reorder_highlight_item_id
        )
        card_rect = QRectF(option.rect.adjusted(3, 3, -3, -3))
        self._draw_card(painter, card_rect, selected=selected, hovered=hovered, pinned=pinned)
        if reorder_highlighted:
            highlight = self._parse_token_color(
                self._tokens.item_selected_border,
                fallback=QColor(45, 166, 224),
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self._color_with_alpha(highlight, 230), 2.5))
            painter.drawRoundedRect(card_rect.adjusted(1, 1, -1, -1), 9.0, 9.0)

        text_rect = option.rect.adjusted(14, 12, -14, -12)
        if pinned:
            text_rect.setLeft(text_rect.left() + 2)
            pin_rect = self._draw_pin_glyph(painter, text_rect)
            text_rect.setRight(max(text_rect.left(), pin_rect.left() - 8))

        content_type = self._row_content_type(index)
        icon_data = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon_data, QIcon) and not icon_data.isNull():
            base_size = option.decorationSize if option.decorationSize.isValid() else QSize(18, 18)
            src_w = max(1, int(base_size.width()))
            src_h = max(1, int(base_size.height()))
            max_icon_h = max(18, text_rect.height())
            max_icon_w = max(18, min(text_rect.width() // 3, 104))
            scale = min(max_icon_w / float(src_w), max_icon_h / float(src_h), 1.0)
            draw_w = max(1, int(round(src_w * scale)))
            draw_h = max(1, int(round(src_h * scale)))
            icon_rect = QRect(
                text_rect.left(),
                text_rect.center().y() - draw_h // 2,
                draw_w,
                draw_h,
            )
            if icon_rect.top() < text_rect.top():
                icon_rect.moveTop(text_rect.top())
            if icon_rect.bottom() > text_rect.bottom():
                icon_rect.moveBottom(text_rect.bottom())

            icon_frame = QRectF(icon_rect.adjusted(-6, -5, 6, 5))
            dark = bool(getattr(self._tokens, "is_dark", False))
            border_color = self._parse_token_color(
                self._tokens.item_border,
                fallback=QColor(70, 84, 106) if dark else QColor(232, 237, 244),
            )
            fill_color = self._parse_token_color(
                self._tokens.input_bg,
                fallback=QColor(46, 56, 72) if dark else QColor(248, 250, 252),
            )
            if content_type == "bundle":
                # 图片合集画两层错位的底板，暗示这是一叠而不是单张。
                for offset, alpha in ((2.8, 54), (1.4, 88)):
                    behind = icon_frame.translated(-offset, -offset)
                    painter.setPen(QPen(self._color_with_alpha(border_color, alpha), 1))
                    painter.setBrush(self._color_with_alpha(fill_color, alpha))
                    painter.drawRoundedRect(behind, 6.0, 6.0)
            painter.setPen(QPen(border_color, 1))
            painter.setBrush(fill_color)
            painter.drawRoundedRect(icon_frame, 6.0, 6.0)
            clip_path = QPainterPath()
            clip_path.addRoundedRect(icon_frame.adjusted(1, 1, -1, -1), 5.0, 5.0)
            painter.save()
            painter.setClipPath(clip_path)
            icon_data.paint(
                painter,
                icon_rect,
                Qt.AlignmentFlag.AlignCenter,
                QIcon.Mode.Normal,
                QIcon.State.On if option.state & QStyle.StateFlag.State_Selected else QIcon.State.Off,
            )
            painter.restore()
            text_rect.setLeft(min(text_rect.right(), int(icon_frame.right()) + 12))

        note_text = str(index.data(self._note_role) or "").strip()
        content_text = str(index.data(self._content_role) or "").strip()
        secondary_text = str(index.data(self._secondary_role) or "").strip()
        type_label = str(index.data(self._type_label_role) or "").strip()
        has_note = bool(index.data(self._has_note_role)) and bool(note_text)
        if not content_text:
            content_text = str(index.data(Qt.ItemDataRole.DisplayRole) or "").strip()
        pill_rect = (
            self._draw_type_pill(painter, text_rect, type_label, content_type)
            if self._show_item_type and type_label
            else QRect()
        )
        main_rect = QRect(text_rect)
        if not pill_rect.isNull():
            main_rect.setRight(max(main_rect.left(), pill_rect.left() - 10))
        secondary_rect = QRect(text_rect.left(), text_rect.bottom() - 20, text_rect.width(), 20)
        main_rect.setBottom(secondary_rect.top() - 3)
        number_row = (
            index.row()
            if self._show_number_hints and 0 <= index.row() < 9
            else -1
        )
        if number_row >= 0:
            secondary_rect.setRight(max(secondary_rect.left(), text_rect.right() - 22))

        if has_note:
            content_rect = self._draw_note_badge_and_content(
                painter=painter,
                rect=main_rect,
                note_text=note_text,
                content_text=content_text,
                selected=selected,
            )
            self._draw_plain_content(
                painter,
                content_rect,
                content_text,
                selected=selected,
                primary=True,
            )
        else:
            self._draw_plain_content(
                painter,
                main_rect,
                content_text,
                selected=selected,
                primary=True,
            )
        if secondary_text:
            self._draw_plain_content(
                painter,
                secondary_rect,
                secondary_text,
                selected=False,
                primary=False,
            )
        if number_row >= 0:
            badge_rect = QRect(text_rect.right() - 16, secondary_rect.center().y() - 8, 16, 16)
            self._draw_row_number_badge(painter, badge_rect, number_row + 1, content_type)
        painter.restore()

    def _draw_card(self, painter: QPainter, rect: QRectF, selected: bool, hovered: bool, pinned: bool = False) -> None:
        dark = bool(getattr(self._tokens, "is_dark", False))

        if selected:
            glow_color = self._parse_token_color(
                self._tokens.item_selected_border,
                fallback=QColor(45, 166, 224),
            )
            for grow, alpha in ((4.0, 54), (2.0, 78)):
                glow = rect.adjusted(-grow, -grow, grow, grow)
                painter.setPen(QPen(self._color_with_alpha(glow_color, alpha), 1.2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(glow, 11.0, 11.0)

        base_fill = self._parse_token_color(
            self._tokens.item_bg,
            fallback=QColor(39, 48, 63) if dark else QColor(255, 255, 255),
        )
        fill = base_fill
        if selected:
            fill = self._parse_token_color(self._tokens.item_selected_bg, fallback=base_fill)
        elif pinned:
            fill = self._blend(base_fill, self._pinned_color, self._PINNED_TINT_RATIO)
        elif hovered:
            fill = base_fill.lighter(112) if dark else QColor(253, 254, 255)
        glass = str(getattr(self._tokens, "glass_strength", "glass"))
        if glass == "standard":
            alpha = 186 if selected else 174 if hovered else 160
        elif glass == "glass":
            alpha = 158 if selected else 135 if hovered else 112
        else:
            alpha = 132 if selected else 110 if hovered else 88
        fill.setAlpha(alpha)
        painter.setBrush(fill)

        border = self._parse_token_color(
            self._tokens.item_selected_border if selected else self._tokens.item_border,
            fallback=QColor(70, 84, 106) if dark else QColor(232, 237, 244),
        )
        border_width = 1.4 if selected else 1.0
        if pinned and not selected:
            border = self._blend(border, self._pinned_color, self._PINNED_BORDER_RATIO)
            border_width = 1.2
        painter.setPen(QPen(border, border_width))
        painter.drawRoundedRect(rect, 9.0, 9.0)
        self._draw_glass_sheen(painter, rect, selected=selected, hovered=hovered)

        if pinned:
            self._draw_pinned_accent_bar(painter, rect)

    def _draw_glass_sheen(
        self,
        painter: QPainter,
        rect: QRectF,
        selected: bool,
        hovered: bool,
    ) -> None:
        """Off-axis liquid-glass face.

        The light comes from the upper left: a diagonal sheen, a specular bloom
        and a rim on top, with a faint bounce light at the bottom edge. Hover and
        selection add a stronger bloom plus an accent tint so the surface reads as
        reacting to the pointer, mirroring iOS 26 Liquid Glass without blurring
        per row (the window-level acrylic already blurs the desktop behind).
        """
        dark = bool(getattr(self._tokens, "is_dark", False))
        active = hovered or selected
        boost = 10 if active else 0
        path = QPainterPath()
        path.addRoundedRect(rect, 9.0, 9.0)

        painter.save()
        painter.setClipPath(path)
        painter.setPen(Qt.PenStyle.NoPen)

        # Diagonal sheen: bright at the lit corner, gone before the middle.
        sheen = QLinearGradient(
            rect.topLeft(),
            QPointF(rect.left() + rect.width() * 0.62, rect.bottom()),
        )
        sheen.setColorAt(0.0, QColor(255, 255, 255, (44 if dark else 58) + boost))
        sheen.setColorAt(0.40, QColor(255, 255, 255, 10 if dark else 16))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(rect, sheen)

        # Specular bloom only on the interactive states: it is the "wet" highlight
        # that makes the glass feel alive, and keeping it off idle rows saves paint.
        if active:
            radius = max(42.0, rect.height() * 1.15)
            bloom = QRadialGradient(
                QPointF(
                    rect.left() + rect.width() * 0.16,
                    rect.top() + rect.height() * 0.10,
                ),
                radius,
            )
            bloom.setColorAt(0.0, QColor(255, 255, 255, 44 if dark else 52))
            bloom.setColorAt(0.55, QColor(255, 255, 255, 8))
            bloom.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(rect, bloom)

        shadow_h = min(16.0, rect.height() * 0.24)
        bottom = QLinearGradient(
            QPointF(rect.left(), rect.bottom() - shadow_h),
            QPointF(rect.left(), rect.bottom()),
        )
        bottom.setColorAt(0.0, QColor(0, 0, 0, 0))
        bottom.setColorAt(1.0, QColor(0, 0, 0, 40 if dark else 16))
        painter.fillRect(
            QRectF(rect.left(), rect.bottom() - shadow_h, rect.width(), shadow_h),
            bottom,
        )
        painter.restore()

        # Selected glass carries a hint of the accent color, like a tinted lens.
        if selected:
            accent = self._parse_token_color(
                self._tokens.item_selected_border,
                fallback=QColor(45, 166, 224),
            )
            tint = QLinearGradient(rect.topLeft(), rect.bottomRight())
            tint.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 34))
            tint.setColorAt(0.55, QColor(accent.red(), accent.green(), accent.blue(), 9))
            tint.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
            painter.save()
            painter.setClipPath(path)
            painter.fillRect(rect, tint)
            painter.restore()

        # Top rim: the lit edge.
        rim = QLinearGradient(
            QPointF(rect.left(), rect.top()),
            QPointF(rect.left(), rect.bottom()),
        )
        rim.setColorAt(0.0, QColor(255, 255, 255, (80 if dark else 140) + boost))
        rim.setColorAt(0.45, QColor(255, 255, 255, 0))
        rim.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(rim), 1.0))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 8.6, 8.6)
        painter.restore()

        # Bottom bounce light: brightest at the center, fading to both sides.
        bounce = QLinearGradient(
            QPointF(rect.left(), 0),
            QPointF(rect.right(), 0),
        )
        bounce.setColorAt(0.0, QColor(255, 255, 255, 0))
        bounce.setColorAt(0.5, QColor(255, 255, 255, 30 if dark else 26))
        bounce.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(bounce), 1.0))
        painter.drawLine(
            QPointF(rect.left() + 7.0, rect.bottom() - 0.9),
            QPointF(rect.right() - 7.0, rect.bottom() - 0.9),
        )
        painter.restore()

    @staticmethod
    def _blend(base: QColor, accent: QColor, ratio: float) -> QColor:
        """Mix accent into base by ratio, keeping the result clean (no muddy lighter())."""
        t = max(0.0, min(1.0, float(ratio)))
        return QColor(
            int(round(base.red() * (1.0 - t) + accent.red() * t)),
            int(round(base.green() * (1.0 - t) + accent.green() * t)),
            int(round(base.blue() * (1.0 - t) + accent.blue() * t)),
        )

    def _draw_pinned_accent_bar(self, painter: QPainter, rect: QRectF) -> None:
        """Rounded accent bar hugging the card's left edge (native status-marker style)."""
        bar_width = 3.0
        inset_y = 8.0
        bar_rect = QRectF(
            rect.left() + 1.0,
            rect.top() + inset_y,
            bar_width,
            max(4.0, rect.height() - inset_y * 2),
        )
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._pinned_color)
        painter.drawRoundedRect(bar_rect, bar_width / 2.0, bar_width / 2.0)
        painter.restore()

    def _draw_pin_glyph(self, painter: QPainter, anchor: QRect) -> QRect:
        """Small pin icon drawn at the card's top-right corner."""
        size = 13
        glyph_rect = QRect(anchor.right() - size, anchor.top(), size, size)
        cx = glyph_rect.center().x() + 0.5
        top = float(glyph_rect.top()) + 1.0
        head_r = 3.4
        head_cy = top + head_r

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = QColor(self._pinned_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        # pin head
        painter.drawEllipse(QRectF(cx - head_r, head_cy - head_r, head_r * 2, head_r * 2))
        # pin needle
        needle = QPainterPath()
        needle.moveTo(cx - 1.15, head_cy + head_r - 0.6)
        needle.lineTo(cx + 1.15, head_cy + head_r - 0.6)
        needle.lineTo(cx, float(glyph_rect.bottom()) - 0.5)
        needle.closeSubpath()
        painter.drawPath(needle)
        painter.restore()
        return glyph_rect

    def _row_content_type(self, index) -> str:
        if not self._type_role:
            return ""
        return str(index.data(self._type_role) or "").strip()

    def _type_accent(self, content_type: str) -> QColor | None:
        """Fixed accent color for a content type, or None to keep the neutral pill."""
        dark = bool(getattr(self._tokens, "is_dark", False))
        pair = self._TYPE_COLORS.get((content_type or "").strip())
        if pair is None:
            return None
        color = QColor(pair[1] if dark else pair[0])
        return color if color.isValid() else None

    def _draw_row_number_badge(
        self,
        painter: QPainter,
        rect: QRect,
        number: int,
        content_type: str = "",
    ) -> None:
        """Small number badge under the type pill; same color family as the pill."""
        bg, border_color, text_color = self._pill_colors(self._type_accent(content_type))
        painter.save()
        badge_font = QFont(painter.font())
        badge_font.setPointSize(max(8, painter.font().pointSize() - 3))
        badge_font.setWeight(QFont.Weight.Medium)
        painter.setFont(badge_font)
        painter.setPen(QPen(border_color, 1))
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(rect), 5.0, 5.0)
        painter.setPen(QPen(text_color))
        painter.drawText(
            rect,
            int(Qt.AlignmentFlag.AlignCenter),
            str(number),
        )
        painter.restore()

    @staticmethod
    def _normalized_color(color_hex: str, fallback: str) -> QColor:
        color = QColor(str(color_hex or "").strip())
        if not color.isValid():
            color = QColor(fallback)
        return color

    @staticmethod
    def _color_with_alpha(color: QColor, alpha: int) -> QColor:
        copy = QColor(color)
        copy.setAlpha(max(0, min(255, int(alpha))))
        return copy

    def _effective_note_color(self) -> QColor:
        """Lighten a dark user note color so it stays readable on dark cards."""
        if not bool(getattr(self._tokens, "is_dark", False)):
            return self._note_color
        color = QColor(self._note_color)
        luminance = (
            0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
        )
        if luminance >= 150:
            return color
        # Blend toward the card's primary text color for guaranteed contrast.
        target = self._parse_token_color(self._tokens.text_primary, fallback=QColor(226, 233, 245))
        ratio = 0.72
        return QColor(
            int(round(color.red() * (1 - ratio) + target.red() * ratio)),
            int(round(color.green() * (1 - ratio) + target.green() * ratio)),
            int(round(color.blue() * (1 - ratio) + target.blue() * ratio)),
        )
    def _draw_type_pill(
        self,
        painter: QPainter,
        rect: QRect,
        type_label: str,
        content_type: str = "",
    ) -> QRect:
        pill_font = QFont(painter.font())
        pill_font.setPointSize(max(9, painter.font().pointSize() - 2))
        pill_font.setWeight(QFont.Weight.Medium)
        fm = QFontMetrics(pill_font)
        label = fm.elidedText(type_label, Qt.TextElideMode.ElideRight, min(64, max(0, rect.width() // 3)))
        if not label:
            return QRect()
        pill_w = fm.horizontalAdvance(label) + 18
        pill_h = max(22, fm.height() + 4)
        pill_rect = QRect(rect.right() - pill_w, rect.top() + 1, pill_w, pill_h)

        accent = self._type_accent(content_type)
        painter.save()
        painter.setFont(pill_font)
        tinted_bg, border_color, text_color = self._pill_colors(accent)
        painter.setPen(QPen(border_color, 1))
        painter.setBrush(tinted_bg)
        painter.drawRoundedRect(QRectF(pill_rect), pill_h / 2.0, pill_h / 2.0)
        painter.setPen(QPen(text_color))
        painter.drawText(
            pill_rect,
            int(Qt.AlignmentFlag.AlignCenter),
            label,
        )
        painter.restore()
        return pill_rect

    def _pill_colors(self, accent: QColor | None) -> tuple[QColor, QColor, QColor]:
        """Shared (background, border, text) colors for pills and number badges."""
        dark = bool(getattr(self._tokens, "is_dark", False))
        if accent is not None:
            base_bg = self._parse_token_color(
                self._tokens.input_bg,
                fallback=QColor(46, 56, 72) if dark else QColor(246, 248, 251),
            )
            bg_ratio = 0.16 if dark else 0.10
            tinted_bg = QColor(
                int(round(accent.red() * bg_ratio + base_bg.red() * (1 - bg_ratio))),
                int(round(accent.green() * bg_ratio + base_bg.green() * (1 - bg_ratio))),
                int(round(accent.blue() * bg_ratio + base_bg.blue() * (1 - bg_ratio))),
            )
            border_color = self._color_with_alpha(accent, 140 if dark else 110)
            return tinted_bg, border_color, accent
        neutral_bg = self._parse_token_color(
            self._tokens.input_bg,
            fallback=QColor(46, 56, 72) if dark else QColor(246, 248, 251),
        )
        border_color = self._parse_token_color(
            self._tokens.item_border,
            fallback=QColor(78, 92, 114) if dark else QColor(215, 222, 232),
        )
        text_color = self._parse_token_color(
            self._tokens.text_secondary,
            fallback=QColor(168, 180, 200) if dark else QColor(100, 112, 128),
        )
        return neutral_bg, border_color, text_color

    def _draw_note_badge_and_content(
        self,
        painter: QPainter,
        rect: QRect,
        note_text: str,
        content_text: str,
        selected: bool,
    ) -> QRect:
        del selected  # Reserved for future selected-state tone adjustments.
        original_font = QFont(painter.font())
        badge_font = QFont(painter.font())
        badge_font.setPointSize(self._note_font_size)
        fm = QFontMetrics(badge_font)

        max_badge_width = max(0, rect.width() - 12)
        elided_note = fm.elidedText(
            note_text,
            Qt.TextElideMode.ElideRight,
            max(0, max_badge_width - self._tokens.note_badge_padding_x * 2),
        )
        badge_text_width = fm.horizontalAdvance(elided_note)
        badge_h = max(20, fm.height() + self._tokens.note_badge_padding_y * 2)
        badge_w = min(
            max_badge_width,
            badge_text_width + self._tokens.note_badge_padding_x * 2,
        )
        if badge_w <= 0:
            return rect

        badge_rect = QRect(
            rect.left(),
            rect.center().y() - badge_h // 2,
            badge_w,
            badge_h,
        )

        bg = QColor(self._note_color)
        bg.setAlpha(max(0, min(255, self._tokens.note_badge_bg_alpha)))
        painter.setPen(QPen(bg.darker(115), 1))
        painter.setBrush(bg)
        painter.drawRoundedRect(
            badge_rect,
            float(self._tokens.note_badge_radius),
            float(self._tokens.note_badge_radius),
        )

        painter.setFont(badge_font)
        painter.setPen(QPen(self._effective_note_color()))
        note_text_rect = badge_rect.adjusted(
            self._tokens.note_badge_padding_x,
            0,
            -self._tokens.note_badge_padding_x,
            0,
        )
        painter.drawText(
            note_text_rect,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            elided_note,
        )
        painter.setFont(original_font)

        content_left = badge_rect.right() + 8
        if content_left >= rect.right():
            return QRect(rect.right(), rect.top(), 0, rect.height())
        return QRect(content_left, rect.top(), rect.right() - content_left, rect.height())

    def _draw_plain_content(
        self,
        painter: QPainter,
        rect: QRect,
        text: str,
        selected: bool,
        primary: bool,
    ) -> None:
        if rect.width() <= 0:
            return
        font = QFont(painter.font())
        if primary:
            font.setWeight(QFont.Weight.Medium)
        else:
            font.setPointSize(max(9, font.pointSize() - 1))
        painter.setFont(font)
        fm = QFontMetrics(painter.font())
        elided = fm.elidedText(text, Qt.TextElideMode.ElideRight, rect.width())
        token = self._tokens.text_primary if primary else self._tokens.text_secondary
        if selected and primary:
            token = self._tokens.item_selected_text or token
        painter.setPen(QPen(self._parse_token_color(token, fallback=QColor(26, 40, 62, 236))))
        painter.drawText(
            rect,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            elided,
        )

    @staticmethod
    def _parse_token_color(token: str, fallback: QColor) -> QColor:
        text = (token or "").strip()
        # 每行绘制会调用十来次，颜色种类其实很少，缓存掉重复的正则解析
        cache_key = (text, int(fallback.rgba()))
        cached = _TOKEN_COLOR_CACHE.get(cache_key)
        if cached is not None:
            return QColor(cached)
        resolved = ClipItemDelegate._resolve_token_color(text, fallback)
        if len(_TOKEN_COLOR_CACHE) >= 512:
            _TOKEN_COLOR_CACHE.clear()
        _TOKEN_COLOR_CACHE[cache_key] = QColor(resolved)
        return resolved

    @staticmethod
    def _resolve_token_color(text: str, fallback: QColor) -> QColor:
        if text == "":
            return QColor(fallback)

        # QColor doesn't reliably parse CSS rgb()/rgba() strings directly.
        m = re.fullmatch(
            r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*(\d{1,3}))?\s*\)",
            text,
            flags=re.IGNORECASE,
        )
        if m:
            r = max(0, min(255, int(m.group(1))))
            g = max(0, min(255, int(m.group(2))))
            b = max(0, min(255, int(m.group(3))))
            a = 255 if m.group(4) is None else max(0, min(255, int(m.group(4))))
            return QColor(r, g, b, a)

        parsed = QColor(text)
        return parsed if parsed.isValid() else QColor(fallback)
