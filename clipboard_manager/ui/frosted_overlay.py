from __future__ import annotations

import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget


class FrostedOverlay(QWidget):
    """Subtle noise + top highlight layered over the translucent window to give
    a frosted-glass texture. Fully click-through and mouse-transparent."""

    def __init__(
        self,
        parent: QWidget | None = None,
        noise_alpha: int = 9,
        rim_radius: int = 0,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._noise = self._build_noise(160, max(1, int(noise_alpha)))
        # >0 draws the glass rim (top highlight + bottom inner shadow) at that radius.
        self._rim_radius = max(0, int(rim_radius))

    @staticmethod
    def _build_noise(size: int, alpha: int) -> QPixmap:
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        for _ in range((size * size) // 6):
            x = random.randint(0, size - 1)
            y = random.randint(0, size - 1)
            value = random.randint(40, 255)
            painter.setPen(QColor(value, value, value, random.randint(0, alpha)))
            painter.drawPoint(x, y)
        painter.end()
        return pixmap

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        clip_radius = float(self._rim_radius)
        if clip_radius > 0:
            # 圆角卡片下把噪点裁进圆角，避免四角出现方形噪点。
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(self.rect()), clip_radius, clip_radius)
            painter.setClipPath(clip)
        painter.drawTiledPixmap(self.rect(), self._noise)
        # 斜向环境光：光源落在左上，面板就不会看起来是一块平涂的底色。
        highlight = QLinearGradient(
            QPointF(0, 0),
            QPointF(self.width() * 0.6, self.height()),
        )
        highlight.setColorAt(0.0, QColor(255, 255, 255, 18))
        highlight.setColorAt(0.2, QColor(255, 255, 255, 0))
        painter.fillRect(self.rect(), highlight)
        # 左上角的镜面高光，模拟玻璃把周围光源反射回来。
        bloom_radius = max(90.0, min(self.width(), self.height()) * 0.65)
        bloom = QRadialGradient(QPointF(0, 0), bloom_radius)
        bloom.setColorAt(0.0, QColor(255, 255, 255, 12))
        bloom.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(QRectF(0, 0, bloom_radius, bloom_radius), bloom)
        if self._rim_radius > 0:
            self._paint_rim(painter)
        painter.end()

    def _paint_rim(self, painter: QPainter) -> None:
        radius = float(self._rim_radius)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() <= 2 or rect.height() <= 2:
            return

        painter.save()
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.setClipPath(path)
        painter.setPen(Qt.PenStyle.NoPen)

        # 顶部内高光，模拟玻璃边缘受光
        top = QLinearGradient(
            QPointF(rect.left(), rect.top()),
            QPointF(rect.left(), rect.top() + min(18.0, rect.height() * 0.3)),
        )
        top.setColorAt(0.0, QColor(255, 255, 255, 74))
        top.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(
            QRectF(rect.left(), rect.top(), rect.width(), min(18.0, rect.height() * 0.3)),
            top,
        )

        # 底部内阴影，和顶部高光一起构成玻璃厚度
        shadow_h = min(14.0, rect.height() * 0.22)
        bottom = QLinearGradient(
            QPointF(rect.left(), rect.bottom() - shadow_h),
            QPointF(rect.left(), rect.bottom()),
        )
        bottom.setColorAt(0.0, QColor(0, 0, 0, 0))
        bottom.setColorAt(1.0, QColor(0, 0, 0, 30))
        painter.fillRect(
            QRectF(rect.left(), rect.bottom() - shadow_h, rect.width(), shadow_h),
            bottom,
        )
        painter.restore()

        rim = QLinearGradient(
            QPointF(rect.left(), rect.top()),
            QPointF(rect.left(), rect.bottom()),
        )
        rim.setColorAt(0.0, QColor(255, 255, 255, 168))
        rim.setColorAt(0.45, QColor(255, 255, 255, 0))
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(rim), 1.0))
        painter.drawRoundedRect(rect, radius, radius)
        painter.restore()
