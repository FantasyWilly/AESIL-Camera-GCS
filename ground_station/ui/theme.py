"""Shared application palette and widget styling."""
STYLESHEET = """
            QWidget { background: #101827; color: #e2e8f0;
                      font-family: 'Segoe UI', 'Microsoft JhengHei'; font-size: 10pt; }
            QFrame#card { background: #192538; border: 1px solid #2b3d54; border-radius: 12px; }
            QLabel { background: transparent; border: none; }
            QLabel#title { font-size: 17pt; font-weight: 700; }
            QLabel#section { font-size: 11pt; font-weight: 700; color: #f8fafc; }
            QLabel#muted { color: #94a3b8; }
            QPushButton { background: #2b3e58; border: 1px solid #405570;
                          border-radius: 7px; padding: 7px 12px; font-weight: 600; }
            QPushButton:hover { background: #395574; border-color: #69b9f0; }
            QPushButton:pressed { background: #126b91; }
            QPushButton#primary { background: #147d9b; border-color: #2495b5; }
            QPushButton#danger { background: #783c4b; border-color: #a25262; }
            QPushButton:disabled, QPushButton#primary:disabled, QPushButton#danger:disabled
                { background: #202d3e; color: #63758c; border-color: #2b3d54; }
            QLineEdit, QComboBox, QSpinBox, QPlainTextEdit { background: #0f1b2b; color: #e2e8f0;
                border: 1px solid #334960; border-radius: 6px; padding: 7px; }
            QLineEdit:focus, QSpinBox:focus { border-color: #38bdf8; }
            QScrollArea { border: none; }
            QScrollBar:vertical { background: #101827; width: 9px; }
            QScrollBar::handle:vertical { background: #405570; border-radius: 4px; min-height: 30px; }
        """
