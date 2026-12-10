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

    # 「厚度」这一层的宽度（逻辑像素）：边缘往里这么深的地方衰减到 0。
    THICKNESS_BAND = 10.0

    def __init__(
        self,
        parent: QWidget | None = None,
        noise_alpha: int = 9,
        rim_radius: int = 0,
        thickness: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._noise = self._build_noise(160, max(1, int(noise_alpha)))
        # >0 draws the glass rim (top highlight + bottom inner shadow) at that radius.
        self._rim_radius = max(0, int(rim_radius))
        # 面板级（而不是卡片级）的玻璃厚度：边缘一圈高光 + 内暗线 + 底部内阴影。
        # 全部是纯绘制，不抓屏、不依赖系统模糊，任何 Windows 版本都成立。
        self._thickness = bool(thickness)
        self._frame: QPixmap | None = None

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

    def resizeEvent(self, event) -> None:
        self._frame = None
        super().resizeEvent(event)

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
        if self._thickness:
            frame = self._thickness_frame()
            if frame is not None:
                painter.drawPixmap(0, 0, frame)
        if self._rim_radius > 0:
            self._paint_rim(painter)
        painter.end()

    # ------------------------------------------------------------------ 厚度层

    def _thickness_frame(self) -> QPixmap | None:
        """边缘厚度，按窗口尺寸缓存 —— 只在 resize 后重建一次。"""
        width, height = self.width(), self.height()
        if width < 8 or height < 8:
            return None
        if self._frame is not None and self._frame.size() == self.size():
            return self._frame

        frame = QPixmap(width, height)
        frame.fill(Qt.GlobalColor.transparent)
        painter = QPainter(frame)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        radius = float(self._rim_radius)
        rect = QRectF(0.5, 0.5, width - 1.0, height - 1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.setClipPath(path)

        # ① 厚度环境光：贴着边缘的一圈，从外沿的 6% 白迅速衰减到 0。
        #    这比「再加一层模糊」更能读出玻璃有厚度，而且不花任何采集成本。
        band = min(self.THICKNESS_BAND, min(width, height) * 0.5)
        steps = max(2, int(round(band)))
        for i in range(steps):
            d0 = band * i / steps
            d1 = band * (i + 1) / steps
            t = (i + 0.5) / steps
            alpha = int(round(20 * (1.0 - t) ** 2))
            if alpha <= 0:
                continue
            ring = QPainterPath()
            ring.setFillRule(Qt.FillRule.OddEvenFill)
            ring.addRoundedRect(
                rect.adjusted(d0, d0, -d0, -d0),
                max(0.0, radius - d0),
                max(0.0, radius - d0),
            )
            ring.addRoundedRect(
                rect.adjusted(d1, d1, -d1, -d1),
                max(0.0, radius - d1),
                max(0.0, radius - d1),
            )
            painter.fillPath(ring, QColor(255, 255, 255, alpha))

        # ② 顶部内高光 + 内侧暗线：一明一暗两条线，比单条亮线更像一块有厚度的玻璃。
        top_h = min(18.0, height * 0.3)
        top = QLinearGradient(
            QPointF(rect.left(), rect.top()),
            QPointF(rect.left(), rect.top() + top_h),
        )
        top.setColorAt(0.0, QColor(255, 255, 255, 46))
        top.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(QRectF(rect.left(), rect.top(), rect.width(), top_h), top)

        # ③ 底部内阴影，和顶部高光一起构成厚度。
        shadow_h = min(14.0, height * 0.22)
        bottom = QLinearGradient(
            QPointF(rect.left(), rect.bottom() - shadow_h),
            QPointF(rect.left(), rect.bottom()),
        )
        bottom.setColorAt(0.0, QColor(0, 0, 0, 0))
        bottom.setColorAt(1.0, QColor(0, 0, 0, 26))
        painter.fillRect(
            QRectF(rect.left(), rect.bottom() - shadow_h, rect.width(), shadow_h),
            bottom,
        )
        painter.end()

        # 边缘高光与暗线用描边画，抗锯齿效果比 fillRect 更干净。
        edge = QPainter(frame)
        edge.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        edge.setBrush(Qt.BrushStyle.NoBrush)

        highlight = QLinearGradient(
            QPointF(rect.left(), rect.top()),
            QPointF(rect.left(), rect.bottom()),
        )
        highlight.setColorAt(0.0, QColor(255, 255, 255, 190))
        highlight.setColorAt(0.38, QColor(255, 255, 255, 30))
        highlight.setColorAt(1.0, QColor(255, 255, 255, 0))
        edge.setPen(QPen(QBrush(highlight), 1.0))
        edge.drawRoundedRect(rect, radius, radius)

        inner = rect.adjusted(1.0, 1.0, -1.0, -1.0)
        if inner.width() > 2 and inner.height() > 2:
            dark = QLinearGradient(
                QPointF(inner.left(), inner.top()),
                QPointF(inner.left(), inner.bottom()),
            )
            dark.setColorAt(0.0, QColor(0, 0, 0, 44))
            dark.setColorAt(0.35, QColor(0, 0, 0, 0))
            edge.setPen(QPen(QBrush(dark), 1.0))
            edge.drawRoundedRect(
                inner, max(0.0, radius - 1.0), max(0.0, radius - 1.0)
            )
        edge.end()

        self._frame = frame
        return frame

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
