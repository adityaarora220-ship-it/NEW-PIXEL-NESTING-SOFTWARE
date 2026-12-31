from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

class PortMap(QWidget):
    def __init__(self):
        super().__init__(); self.dual = False; self.setMinimumSize(210, 120)
    def paintEvent(self, _):
        p = QPainter(self)
        p.drawText(10, 20, "Port Map (T-1000S / T-8000)")
        pins = [("V+", "#ff3b30"), ("GND", "#777777"), ("P1", "#ff6b61")] + ([("P2", "#22d3ee")] if self.dual else [])
        for i, (name, color) in enumerate(pins):
            x = 10 + i * 50
            p.fillRect(x, 35, 40, 40, QColor(color)); p.drawText(x + 8, 95, name)
