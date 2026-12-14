from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

from .icons import line_icon
from .theme import ThemeTokens


class TitleBar(QWidget):
    """Frameless window header: icon + title, drag area and window buttons."""

    pin_toggled = Signal(bool)
    minimize_requested = Signal()
    maximize_requested = Signal()
    quit_requested = Signal()

    _HEIGHT = 40

    def __init__(
        self,
        title: str,
        icon: Optional[QPixmap] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("titleBar")
        self.setFixedHeight(self._HEIGHT)

        self._normal_color = "#4a5866"
        self._accent_color = "#1677c8"
        self._pin_active = False
        self._maximized = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 6, 0)
        layout.setSpacing(8)

        self._icon_label = QLabel(self)
        self._icon_label.setFixedSize(18, 18)
        if icon is not None and not icon.isNull():
            self._icon_label.setPixmap(icon.scaled(18, 18, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        layout.addWidget(self._icon_label)

        self._title_label = QLabel(title, self)
        self._title_label.setObjectName("titleBarTitle")
        layout.addWidget(self._title_label)
        layout.addStretch(1)

        self._maximize_enabled = True

        # Windows-style window buttons, shown only where they make sense
        # (the main panel); dialogs keep just the close button.
        self._pin_btn = self._make_button("pin", "固定在最前")
        self._pin_btn.setCheckable(True)
        self._pin_btn.toggled.connect(self.pin_toggled.emit)
        layout.addWidget(self._pin_btn)

        self._minimize_btn = self._make_button("minimize", "最小化")
        self._minimize_btn.clicked.connect(self.minimize_requested.emit)
        layout.addWidget(self._minimize_btn)

        self._maximize_btn = self._make_button("maximize", "全屏")
        self._maximize_btn.clicked.connect(self.maximize_requested.emit)
        layout.addWidget(self._maximize_btn)

        self._close_btn = self._make_button("close", "关闭")
        self._close_btn.setObjectName("titleBarCloseButton")
        self._close_btn.clicked.connect(self.quit_requested.emit)
        layout.addWidget(self._close_btn)

        for button in (self._pin_btn, self._minimize_btn, self._maximize_btn):
            button.setVisible(False)

    def _make_button(self, icon_kind: str, tooltip: str) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName("titleBarButton")
        button.setToolTip(tooltip)
        button.setFixedSize(QSize(30, 26))
        button.setIcon(line_icon(icon_kind, "#4a5866", 15))
        button.setIconSize(QSize(15, 15))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoRaise(True)
        return button

    def set_title(self, title: str) -> None:
        self._title_label.setText(title)

    def set_pin_visible(self, visible: bool) -> None:
        self._pin_btn.setVisible(bool(visible))

    def set_minimize_visible(self, visible: bool) -> None:
        self._minimize_btn.setVisible(bool(visible))

    def set_maximize_visible(self, visible: bool) -> None:
        self._maximize_btn.setVisible(bool(visible))

    def set_pin_active(self, active: bool) -> None:
        self._pin_active = bool(active)
        self._pin_btn.blockSignals(True)
        self._pin_btn.setChecked(self._pin_active)
        self._pin_btn.blockSignals(False)
        self._pin_btn.setToolTip("取消固定在最前" if self._pin_active else "固定在最前")
        self._refresh_icons()

    def set_maximized(self, maximized: bool) -> None:
        self._maximized = bool(maximized)
        self._maximize_btn.setToolTip("还原窗口" if self._maximized else "全屏")
        self._refresh_icons()

    def set_close_visible(self, visible: bool) -> None:
        self._close_btn.setVisible(bool(visible))

    def set_close_tooltip(self, tooltip: str) -> None:
        self._close_btn.setToolTip(str(tooltip))

    def set_maximize_enabled(self, enabled: bool) -> None:
        self._maximize_enabled = bool(enabled)

    def _refresh_icons(self) -> None:
        normal = self._normal_color
        self._pin_btn.setIcon(
            line_icon("pin", self._accent_color if self._pin_active else normal, 15)
        )
        self._minimize_btn.setIcon(line_icon("minimize", normal, 15))
        self._maximize_btn.setIcon(
            line_icon("restore" if self._maximized else "maximize", normal, 15)
        )
        self._close_btn.setIcon(line_icon("close", normal, 15))

    def apply_theme(self, tokens: ThemeTokens) -> None:
        dark = bool(getattr(tokens, "is_dark", False))
        self._normal_color = "#c8d3e2" if dark else "#4a5866"
        self._accent_color = str(getattr(tokens, "accent_bg", "#1677c8"))
        self._refresh_icons()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.window()
            handle = window.windowHandle()
            if handle is not None:
                begin = getattr(window, "begin_system_drag", None)
                if begin is not None:
                    begin()
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._maximize_enabled:
            window = self.window()
            if window.isMaximized():
                window.showNormal()
            else:
                window.showMaximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
