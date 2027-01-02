from PySide6.QtCore import QPointF
from PySide6.QtGui import QAction, QPainterPath, QPolygonF
from PySide6.QtWidgets import (QDockWidget, QDoubleSpinBox, QFileDialog, QFormLayout,
    QLabel, QMainWindow, QMessageBox, QWidget)
from PySide6.QtCore import Qt
from .geometry import load_dxf
from .ui import Canvas
from .busy import busy

def shape(poly):
    path = QPainterPath()
    for ring in [poly.exterior, *poly.interiors]:
        path.addPolygon(QPolygonF([QPointF(*c) for c in ring.coords]))
    return path

class Workspace(QMainWindow):
    def __init__(self):
        super().__init__()
        self.letters = []
        self.canvas = Canvas(); self.setCentralWidget(self.canvas)
        self.bar = self.addToolBar("Tools"); self.bar.setMovable(False)
        panel = QWidget(); self.form = QFormLayout(panel)
        self.info = QLabel("Open a DXF file."); self.info.setMargin(10); self.info.setWordWrap(True)
        for title, w, side in (("Settings", panel, Qt.LeftDockWidgetArea), ("Results", self.info, Qt.RightDockWidgetArea)):
            d = QDockWidget(title); d.setWidget(w); self.addDockWidget(side, d)

    def button(self, text, slot):
        a = QAction(text, self); a.triggered.connect(slot); self.bar.addAction(a); return a

    def spin(self, label, value, lo=0.0, hi=10000.0):
        s = QDoubleSpinBox(); s.setRange(lo, hi); s.setValue(value); self.form.addRow(label, s); return s

    def open(self):
        name, _ = QFileDialog.getOpenFileName(self, "Open DXF", "", "DXF (*.dxf)")
        if name:
            try:
                letters = busy(self, "Reading DXF…", lambda tick: load_dxf(name)[0])
                if letters is not None:
                    self.load(letters)
            except Exception as e:
                QMessageBox.critical(self, "Import failed", str(e))

    def ask_save(self):
        return QFileDialog.getSaveFileName(self, "Export DXF", "output.dxf", "DXF (*.dxf)")[0]

    def fit(self):
        r = self.canvas.scene().itemsBoundingRect()
        if not r.isEmpty():
            self.canvas.fitInView(r.adjusted(-20, -20, 20, 20), Qt.KeepAspectRatio)
