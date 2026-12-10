"""Video widget combining selection, latency overlay and optional reticle."""
from PyQt6.QtGui import QColor, QPainter, QPen
from ground_station.ui.video_selection import SelectableVideoLabel


class VideoDisplay(SelectableVideoLabel):
    """Paint a display-only reticle without altering received camera frames."""

    def __init__(self, text):
        super().__init__(text)
        self.crosshair_enabled = False

    def set_crosshair(self, enabled):
        self.crosshair_enabled = enabled
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        pixmap = self.pixmap()
        if not self.crosshair_enabled or pixmap is None or pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setClipRect(self.contentsRect())
        center = self.contentsRect().center()
        x, y = center.x(), center.y()
        # A dark outline keeps the green reticle visible over bright imagery.
        for color, width in [(QColor(0, 0, 0, 210), 4), (QColor("#5eff9b"), 2)]:
            painter.setPen(QPen(color, width))
            painter.drawLine(x - 24, y, x - 6, y)
            painter.drawLine(x + 6, y, x + 24, y)
            painter.drawLine(x, y - 24, x, y - 6)
            painter.drawLine(x, y + 6, x, y + 24)
            painter.drawPoint(x, y)
        painter.end()


