"""Shared card, action button and accessible switch widgets."""
from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QFrame, QVBoxLayout, QLabel, QPushButton, QCheckBox


def make_card(title):
    card = QFrame()
    card.setObjectName("card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 14)
    layout.setSpacing(8)
    label = QLabel(title)
    label.setObjectName("section")
    layout.addWidget(label)
    return card, layout

def make_button(label, callback, style=""):
    button = QPushButton(label)
    button.setObjectName(style)
    button.clicked.connect(callback)
    return button


class ToggleSwitch(QCheckBox):
    """Independent keyboard-accessible switch with an explicit on/off thumb."""
    def __init__(self, text):
        super().__init__(text)
        self.setMinimumHeight(32)
        self.setStyleSheet('QCheckBox { background: transparent; }')

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#22b8a0' if self.isChecked() else '#405570'))
        painter.drawRoundedRect(QRectF(2, 7, 36, 20), 10, 10)
        painter.setBrush(QColor('#effffb'))
        painter.drawEllipse(QRectF(20 if self.isChecked() else 4, 9, 16, 16))
        painter.setPen(QColor('#e2e8f0'))
        painter.drawText(self.rect().adjusted(50, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
        if self.hasFocus():
            painter.setPen(QColor('#38bdf8'))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 5, 5)
        painter.end()


