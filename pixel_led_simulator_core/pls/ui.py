import math, sys
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QAction, QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QDoubleSpinBox,
    QFileDialog, QFormLayout, QGraphicsScene, QGraphicsView, QLabel, QMainWindow,
    QMessageBox, QWidget)
from .engine import Config, layout, stats
from .exporters import export_csv, export_dxf, export_pdf
from .geometry import load_dxf
from .tools import Tools
from . import arrange
from .portmap import PortMap

class Canvas(QGraphicsView):
    def __init__(self):
        self._scene = QGraphicsScene()  # keep a reference or it is garbage collected
        super().__init__(self._scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.scale(1, -1)
    def wheelEvent(self, e):
        f = 1.2 if e.angleDelta().y() > 0 else 1 / 1.2
        self.scale(f, f)
    def drawBackground(self, p, r):
        p.fillRect(r, QColor("#10141a"))
        p.setPen(QPen(QColor("#222a35"), 0))
        step = 10 if r.width() < 800 else 100
        x = math.floor(r.left() / step) * step
        while x < r.right():
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom())); x += step
        y = math.floor(r.top() / step) * step
        while y < r.bottom():
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y)); y += step

def pen(color, width=0):
    p = QPen(QColor(color), width); p.setCosmetic(True); return p

class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Pixel LED Module Simulator - by Aditya Arora")
        self.resize(1280, 800)
        self.file, self.letters, self.ports = None, [], []
        self.canvas = Canvas(); self.setCentralWidget(self.canvas)
        bar = self.addToolBar("Main"); bar.setMovable(False)
        for text, slot in (("Open DXF", self.open), ("Fit", self.fit), ("Export DXF", lambda: self.save("dxf")),
                           ("Wiring PDF", lambda: self.save("pdf")), ("BOM CSV", lambda: self.save("csv"))):
            a = QAction(text, self); a.triggered.connect(slot); bar.addAction(a)
        panel = QWidget(); form = QFormLayout(panel)
        def spin(label, value, lo=0.0, hi=1000.0, suffix=" mm"):
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setValue(value); s.setSuffix(suffix)
            s.setKeyboardTracking(False); s.valueChanged.connect(self.recompute)
            form.addRow(label, s); return s
        self.unit = QComboBox(); self.unit.addItems(["auto", "mm", "cm", "inch", "m"])
        self.unit.currentTextChanged.connect(self.reload); form.addRow("DXF units", self.unit)
        self.diameter = spin("Module diameter", 12, 1)
        self.margin = spin("Wall margin", 3)
        self.gap = spin("Min gap", 3)
        self.pitch = spin("LED spacing (pitch)", 25, 1)
        self.row = spin("Row spacing (0 = pitch)", 0)
        self.hint = QLabel(); self.hint.setWordWrap(True); form.addRow(self.hint)
        self.fill_gap = spin("Border-to-fill gap", 2)
        self.watts = spin("Watts per pixel", 0.3, 0.01, 10, " W")
        self.volts = QComboBox(); self.volts.addItems(["12", "5"]); form.addRow("Voltage", self.volts)
        self.mode = QComboBox(); self.mode.addItems(["Single port (1024)", "Dual port (2x512)"])
        form.addRow("Controller", self.mode)
        self.cw = QCheckBox("Clockwise"); self.cw.setChecked(True)
        self.numbers = QCheckBox("Numbers"); self.wires = QCheckBox("Wiring"); self.wires.setChecked(True)
        for w in (self.cw, self.numbers, self.wires):
            form.addRow(w)
        self.volts.currentTextChanged.connect(self.recompute)
        self.mode.currentIndexChanged.connect(self.recompute)
        self.cw.toggled.connect(self.recompute)
        self.numbers.toggled.connect(self.draw); self.wires.toggled.connect(self.draw)
        self.info = QLabel("Open a DXF file to begin."); self.info.setMargin(10)
        self.info.setAlignment(Qt.AlignTop)
        for title, widget, side in (("Settings", panel, Qt.LeftDockWidgetArea),
                                    ("Live stats", self.info, Qt.RightDockWidgetArea)):
            d = QDockWidget(title); d.setWidget(widget); self.addDockWidget(side, d)
        self.tools = Tools(self)
        self.portmap = PortMap(); d = QDockWidget("Port Map"); d.setWidget(self.portmap)
        self.addDockWidget(Qt.RightDockWidgetArea, d)

    def open(self):
        name, _ = QFileDialog.getOpenFileName(self, "Open DXF", "", "DXF (*.dxf)")
        if name:
            self.file, self.ports = name, []; self.tools.reset(); self.reload(); self.fit()

    def reload(self):
        if not self.file:
            return
        try:
            self.letters, unit = load_dxf(self.file, self.unit.currentText())
        except Exception as e:
            QMessageBox.critical(self, "Import failed", str(e)); return
        self.statusBar().showMessage(f"{len(self.letters)} letters, units: {unit}")
        self.recompute()

    def recompute(self):
        least = self.diameter.value() + self.gap.value()
        self.pitch.blockSignals(True); self.pitch.setMinimum(least); self.pitch.blockSignals(False)
        self.hint.setText(f"Smallest pitch for this module: {least:.1f} mm")
        cfg = Config(self.diameter.value(), self.margin.value(), self.gap.value(), self.pitch.value(),
                     self.fill_gap.value(), self.cw.isChecked(), self.mode.currentIndex() == 1, modes=self.tools.modes, full=self.tools.full, row=self.row.value())
        self.tools.remember()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.ports = layout(self.letters, cfg)
        finally:
            QApplication.restoreOverrideCursor()
        arrange.tidy(self.tools)
        self.draw()

    def summary(self):
        return stats(self.ports, self.watts.value(), int(self.volts.currentText()))

    def draw_keep(self, selected):
        self.draw(); self.tools.selected = selected

    def draw(self):
        self._draw()
        sc = self.canvas.scene()
        for port in self.ports:
            if port.pixels:
                for text, q in ((f"▶ {port.name} START", port.pixels[0]), (f"{port.name} END", port.pixels[-1])):
                    t = sc.addSimpleText(text); t.setBrush(QColor("#ffd166"))
                    t.setFlag(t.GraphicsItemFlag.ItemIgnoresTransformations); t.setPos(q[0], q[1])

    def _draw(self):
        sc = self.canvas.scene(); sc.clear(); self.tools.selected = []
        self.portmap.dual = self.mode.currentIndex() == 1; self.portmap.update()
        for poly in self.letters:
            path = QPainterPath()
            for ring in [poly.exterior, *poly.interiors]:
                path.addPolygon(QPolygonF([QPointF(*c) for c in ring.coords]))
            sc.addPath(path, pen("#d0d6de", 1.5))
        r = self.diameter.value() / 2
        for port in self.ports:
            color = "#ff6b61" if port.name == "P1" else "#22d3ee"
            if self.wires.isChecked():
                for wire in port.wires:
                    path = QPainterPath(QPointF(*wire[0]))
                    for c in wire[1:]:
                        path.lineTo(*c)
                    sc.addPath(path, pen(color, 1))
            for n, (x, y, _) in enumerate(port.pixels, 1):
                sc.addEllipse(x - r, y - r, 2 * r, 2 * r, pen(color), QBrush(QColor(color if n > 1 else "#3ddc84")))
                if self.numbers.isChecked():
                    t = sc.addSimpleText(str(n)); t.setBrush(QColor("white"))
                    t.setScale(r / 14); t.setTransform(t.transform().scale(1, -1)); t.setPos(x - r / 2, y + r / 2)
        if self.letters:
            s = self.summary()
            rows = [f"Pixels: {s['total']}"]
            for name, count, load in s["ports"]:
                rows.append(f"{name}: {count} px ({load:.0f}%)" + ("  OVER LIMIT" if load > 100 else ""))
            rows += [f"Load: {s['watts']:.1f} W / {s['amps']:.1f} A",
                     f"PSU (+20%): {s['psu_watts']:.0f} W", "", "Wire: V+  GND  DATA"]
            self.info.setText("\n".join(rows))

    def fit(self):
        r = self.canvas.scene().itemsBoundingRect()
        if not r.isEmpty():
            self.canvas.fitInView(r.adjusted(-20, -20, 20, 20), Qt.KeepAspectRatio)

    def save(self, kind):
        if not self.letters:
            return
        name, _ = QFileDialog.getSaveFileName(self, "Export", f"layout.{kind}", f"*.{kind}")
        if not name:
            return
        try:
            if kind == "dxf":
                export_dxf(name, self.letters, self.ports, self.diameter.value() / 2)
            elif kind == "pdf":
                export_pdf(name, self.letters, self.ports, self.summary())
            else:
                export_csv(name, self.summary())
        except Exception as e:
            QMessageBox.critical(self, "Export failed", str(e))

def run():
    app = QApplication(sys.argv); app.setStyle("Fusion")
    w = Window(); w.show(); sys.exit(app.exec())
