from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .theme import current_theme_tokens, window_backdrop_alpha, window_backdrop_stops


class GlassBackdrop(QWidget):
    """窗口根控件：自己画那层半透明底色和 1px 边框。

    以前这层底色写在 stylesheet 的 `#rootGlass` / `#glassDialogRoot` 里，
    于是「背景模糊」开关会改 stylesheet，触发整个应用重新 polish。设置窗口
    开着时一次要 0.6~0.8 秒，用户感觉就是点「应用」卡住了。

    现在底色和边框都在 paintEvent 里画：切换模糊只让这一层重绘，不再碰
    stylesheet。
    """

    def paintEvent(self, event) -> None:
        tokens = current_theme_tokens()
        rect = self.rect()
        painter = QPainter(self)
        try:
            alpha = window_backdrop_alpha(tokens)
            if alpha > 0:
                gradient = QLinearGradient(
                    QPointF(rect.left(), rect.top()),
                    QPointF(rect.right() + 1, rect.bottom() + 1),
                )
                for position, color_hex in window_backdrop_stops(tokens):
                    color = QColor(color_hex)
                    color.setAlpha(alpha)
                    gradient.setColorAt(position, color)
                painter.fillRect(rect, gradient)
            border = QColor(tokens.panel_border)
            if border.isValid():
                painter.setPen(QPen(border, 1))
                painter.drawRect(
                    QRectF(rect.left() + 0.5, rect.top() + 0.5,
                           rect.width() - 1.0, rect.height() - 1.0)
                )
        finally:
            painter.end()
