"""Image-space selection over a centered, aspect-preserving QLabel pixmap."""
import math
import time
from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPainterPath
from PyQt6.QtWidgets import QLabel


class SelectableVideoLabel(QLabel):
    stop_requested = pyqtSignal()
    box_selected = pyqtSignal(dict)
    point_selected = pyqtSignal(int, int)

    def __init__(self, text):
        super().__init__(text)
        self.frame_size = (0, 0)
        self.latency_text = ""
        self._latency_updated_at = None
        self.draw_enabled = False
        self.yolo_enabled = False
        self.anchor = None
        self.cursor_point = None

    def set_selection_modes(self, draw, yolo):
        self.draw_enabled, self.yolo_enabled = draw, yolo
        self.anchor = None
        self.setCursor(Qt.CursorShape.CrossCursor if draw or yolo else Qt.CursorShape.ArrowCursor)
        self.update()

    def clear(self):
        self.anchor = None
        self.frame_size = (0, 0)
        self.latency_text = ""
        self._latency_updated_at = None
        super().clear()

    def update_latency(self, text):
        now = time.monotonic()
        if self._latency_updated_at is None or now - self._latency_updated_at >= 0.5:
            self._latency_updated_at = now
            self.latency_text = text
            self.update()

    def image_rect(self):
        pixmap = self.pixmap()
        if pixmap is None or pixmap.isNull() or min(self.frame_size) <= 0:
            return QRectF()
        size = pixmap.deviceIndependentSize()
        return QRectF((self.width() - size.width()) / 2,
                      (self.height() - size.height()) / 2, size.width(), size.height())

    def image_point(self, point):
        rect = self.image_rect()
        w, h = self.frame_size
        return (max(0, min(w, (point.x() - rect.x()) * w / rect.width())),
                max(0, min(h, (point.y() - rect.y()) * h / rect.height())))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.anchor = None
            self.cursor_point = None
            self.update()
            self.stop_requested.emit()
            event.accept()
            return
        if (event.button() == Qt.MouseButton.LeftButton and (self.draw_enabled or self.yolo_enabled)
                and self.image_rect().contains(event.position())):
            self.anchor = event.position()
            self.cursor_point = self.anchor
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.anchor is not None:
            self.cursor_point = event.position()
            self.update()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.anchor is None:
            super().mouseReleaseEvent(event)
            return
        anchor, self.anchor = self.anchor, None
        end = event.position()
        self.update()
        if self.image_rect().isEmpty():
            return
        start_xy, end_xy = self.image_point(anchor), self.image_point(end)
        if (end - anchor).manhattanLength() < 6:
            if self.yolo_enabled and self.image_rect().contains(end):
                self.point_selected.emit(min(self.frame_size[0] - 1, int(end_xy[0])),
                                         min(self.frame_size[1] - 1, int(end_xy[1])))
        elif self.draw_enabled:
            x, y = (int(min(a, b)) for a, b in zip(start_xy, end_xy))
            right, bottom = (math.ceil(max(a, b)) for a, b in zip(start_xy, end_xy))
            if right > x and bottom > y:
                self.box_selected.emit(dict(x=x, y=y, w=right-x, h=bottom-y))

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.latency_text:
            painter = QPainter(self)
            rect = self.image_rect()
            if rect.isEmpty():
                rect = QRectF(self.rect())
            font = self.font()
            if font.pointSizeF() > 0:
                font.setPointSizeF(font.pointSizeF() * 1.5)
            else:
                font.setPixelSize(round(font.pixelSize() * 1.5))
            painter.setFont(font)
            metrics = painter.fontMetrics()
            text = metrics.elidedText(self.latency_text, Qt.TextElideMode.ElideRight,
                                      max(0, int(rect.width() - 24)))
            x = rect.right() - 12 - metrics.horizontalAdvance(text)
            y = rect.top() + 12 + metrics.ascent()
            path = QPainterPath()
            path.addText(x, y, font, text)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.strokePath(path, QPen(QColor('black'), 2.5, Qt.PenStyle.SolidLine,
                                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.fillPath(path, QColor('white'))
            painter.end()
        if self.anchor is not None and self.draw_enabled:
            painter = QPainter(self)
            painter.setClipRect(self.image_rect())
            painter.setPen(QPen(QColor('#5ee2bc'), 2))
            painter.setBrush(QColor(94, 226, 188, 35))
            painter.drawRect(QRectF(self.anchor, self.cursor_point).normalized())
            painter.end()
