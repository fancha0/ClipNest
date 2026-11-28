from __future__ import annotations

from typing import Optional

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRect,
    Qt,
)
from PySide6.QtGui import QColor, QGuiApplication, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .frosted_overlay import FrostedOverlay
from .item_presenter import PreviewCard
from .theme import current_theme_tokens


def _rgba(color: str, alpha: int) -> str:
    value = QColor(color)
    if not value.isValid():
        value = QColor("#ffffff")
    return f"rgba({value.red()}, {value.green()}, {value.blue()}, {max(0, min(255, int(alpha)))})"


class ItemPreviewPopup(QWidget):
    """Frameless glass card used for the item hover preview.

    The card is mouse-transparent and never activates, so hovering the list keeps
    working while it is visible.
    """

    _WIDTH = 380
    _GAP = 12
    _MAX_IMAGE_HEIGHT = 180

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setObjectName("itemPreviewPopup")

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self._root = QWidget(self)
        self._root.setObjectName("itemPreviewRoot")
        shell.addWidget(self._root)

        layout = QVBoxLayout(self._root)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        self._type_label = QLabel(self._root)
        self._type_label.setObjectName("itemPreviewType")
        header.addWidget(self._type_label)
        header.addStretch(1)
        self._time_label = QLabel(self._root)
        self._time_label.setObjectName("itemPreviewMeta")
        header.addWidget(self._time_label)
        layout.addLayout(header)

        content_width = self._WIDTH - 28
        self._note_label = QLabel(self._root)
        self._note_label.setObjectName("itemPreviewNote")
        self._note_label.setWordWrap(True)
        self._note_label.setFixedWidth(content_width)
        self._note_label.hide()
        layout.addWidget(self._note_label)

        self._image_label = QLabel(self._root)
        self._image_label.setObjectName("itemPreviewImage")
        self._image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image_label.hide()
        layout.addWidget(self._image_label)

        self._body_label = QLabel(self._root)
        self._body_label.setObjectName("itemPreviewBody")
        self._body_label.setWordWrap(True)
        self._body_label.setTextFormat(Qt.TextFormat.PlainText)
        self._body_label.setFixedWidth(content_width)
        layout.addWidget(self._body_label)

        self._meta_label = QLabel(self._root)
        self._meta_label.setObjectName("itemPreviewMeta")
        self._meta_label.setWordWrap(True)
        self._meta_label.setFixedWidth(content_width)
        layout.addWidget(self._meta_label)

        self._divider = QFrame(self._root)
        self._divider.setObjectName("itemPreviewDivider")
        self._divider.setFixedHeight(1)
        layout.insertWidget(layout.indexOf(self._meta_label), self._divider)

        self._frosted = FrostedOverlay(self._root, rim_radius=14)
        self._frosted.setGeometry(self._root.rect())
        # 噪点层压在卡片底色之上、文字之下，避免盖住内容。
        self._frosted.lower()

        self.setFixedWidth(self._WIDTH)
        self._apply_theme()
        self._root.installEventFilter(self)

        # 120ms 的淡入 + 轻微上浮，接近 LeiBox 里 fluid tooltip 的出现节奏。
        self._reveal_group = QParallelAnimationGroup(self)
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(130)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._slide_anim = QPropertyAnimation(self, b"pos", self)
        self._slide_anim.setDuration(160)
        self._slide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._reveal_group.addAnimation(self._fade_anim)
        self._reveal_group.addAnimation(self._slide_anim)

    def _start_reveal(self, target: QPoint) -> None:
        self._reveal_group.stop()
        self.setWindowOpacity(0.0)
        self.move(target.x(), target.y() + 6)
        self.show()
        self.raise_()
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._slide_anim.setStartValue(QPoint(target.x(), target.y() + 6))
        self._slide_anim.setEndValue(QPoint(target))
        self._reveal_group.start()

    def hideEvent(self, event) -> None:
        self._reveal_group.stop()
        super().hideEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if watched is self._root and event.type() == QEvent.Type.Resize:
            self._sync_overlay()
        return super().eventFilter(watched, event)

    def _sync_overlay(self) -> None:
        self._frosted.setGeometry(self._root.rect())
        self._frosted.lower()

    def show_card(self, card: PreviewCard, anchor_rect: QRect) -> None:
        self._apply_theme()
        self._type_label.setText(card.type_label)
        self._time_label.setText(card.time_text)

        if card.note_text:
            self._note_label.setText(f"备注：{card.note_text}")
            self._note_label.show()
        else:
            self._note_label.clear()
            self._note_label.hide()

        pixmap = self._decode_image(card.image_blob)
        if pixmap is not None:
            scaled = pixmap.scaled(
                self._WIDTH - 28,
                self._MAX_IMAGE_HEIGHT,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._image_label.setPixmap(scaled)
            self._image_label.setFixedSize(scaled.size())
            self._image_label.show()
        else:
            self._image_label.clear()
            self._image_label.hide()

        self._body_label.setText(card.body_text)
        self._body_label.setVisible(bool(card.body_text))
        has_meta = bool(card.meta_text)
        self._meta_label.setText(card.meta_text)
        self._meta_label.setVisible(has_meta)
        self._divider.setVisible(has_meta)

        self._root.layout().activate()
        self.adjustSize()
        # adjustSize 后布局才会把根容器缩到最终尺寸，这里强制同步一次几何，
        # 否则噪点层会停留在默认 640x480 的大小上。
        self.layout().activate()
        self._root.layout().activate()
        self._sync_overlay()
        target = self._target_position(anchor_rect)
        if self.isVisible():
            self._reveal_group.stop()
            self.setWindowOpacity(1.0)
            self.move(target)
            self.raise_()
        else:
            self._start_reveal(target)

    def _decode_image(self, blob: Optional[bytes]) -> Optional[QPixmap]:
        if not blob:
            return None
        pixmap = QPixmap()
        if not pixmap.loadFromData(blob, "PNG"):
            return None
        return pixmap

    def _target_position(self, anchor: QRect) -> QPoint:
        screen = QGuiApplication.screenAt(anchor.center())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return QPoint(anchor.right() + self._GAP, anchor.top())
        available = screen.availableGeometry()

        x = anchor.right() + self._GAP
        if x + self.width() > available.right():
            x = anchor.left() - self.width() - self._GAP
        x = max(available.left() + 4, min(x, available.right() - self.width() - 4))

        y = anchor.top()
        if y + self.height() > available.bottom():
            y = available.bottom() - self.height() - 4
        y = max(available.top() + 4, y)
        return QPoint(x, y)

    def _apply_theme(self) -> None:
        tokens = current_theme_tokens()
        alpha = 234 if tokens.is_dark else 242
        start = _rgba(tokens.window_start, alpha)
        end = _rgba(tokens.window_end, alpha)
        base = _rgba(tokens.main_window_bg, alpha)
        small = max(10, int(tokens.base_font_size) - 2)
        accent = tokens.accent_bg
        divider = _rgba(tokens.text_secondary, 48 if tokens.is_dark else 34)
        self.setStyleSheet(
            f"""
            QWidget#itemPreviewRoot {{
                background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1,
                    stop: 0 {start}, stop: 0.55 {end}, stop: 1 {base});
                border: 1px solid {tokens.panel_border};
                border-radius: 14px;
            }}
            QLabel {{
                background: transparent;
            }}
            QLabel#itemPreviewType {{
                color: {accent};
                background: {_rgba(accent, 34)};
                border: 1px solid {_rgba(accent, 70)};
                border-radius: 8px;
                padding: 2px 8px;
                font-size: {small}px;
                font-weight: 600;
            }}
            QLabel#itemPreviewNote {{
                color: {tokens.text_primary};
                background: {_rgba(accent, 18)};
                border-left: 3px solid {accent};
                border-radius: 6px;
                padding: 4px 8px;
                font-size: {small}px;
            }}
            QLabel#itemPreviewBody {{
                color: {tokens.text_primary};
                font-size: {tokens.base_font_size}px;
            }}
            QFrame#itemPreviewDivider {{
                background: {divider};
                border: none;
                margin-top: 2px;
            }}
            QLabel#itemPreviewMeta {{
                color: {tokens.text_secondary};
                font-size: {small}px;
            }}
            """
        )