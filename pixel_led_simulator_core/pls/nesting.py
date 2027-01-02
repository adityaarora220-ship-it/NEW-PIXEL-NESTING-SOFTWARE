"""Workspace 3: laser / CNC sheet nesting."""
import time
import ezdxf
from shapely.strtree import STRtree
from .busy import busy
from .fastnest import nest
from PySide6.QtGui import QBrush
import shapely
from shapely import affinity
from shapely.geometry import Polygon, box
from PySide6.QtGui import QColor
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLineEdit
from .base import Workspace, shape
from .ui import pen

UNITS = {"mm": 1.0, "cm": 10.0, "inch": 25.4, "ft": 304.8}
SHEETS = {"47x38 in": (1193.8, 965.2), "8x4 ft": (2438.4, 1219.2), "Custom": None}

COLORS = ['#f8c8c8', '#c8e6f8', '#fdeaa8', '#cdeccd', '#e3d1f4', '#fbd6b0']

class NestWS(Workspace):
    def __init__(self, source):
        super().__init__()
        self.source, self.sheets = source, []
        self.unit = QComboBox(); self.unit.addItems(UNITS); self.form.addRow("Units", self.unit); self.scale = 1.0
        self.sheet = QComboBox(); self.sheet.addItems(SHEETS); self.form.addRow("Sheet", self.sheet)
        self.w = self.spin("Custom width", 1220, 0.1, 100000); self.h = self.spin("Custom height", 610, 0.1, 100000)
        self.gap = self.spin("Part gap", 5, 0.001, 1000)
        self.copies = self.spin("Copies", 1, 1, 100); self.copies.setDecimals(0)
        self.method = QComboBox(); self.method.addItems(["Contour", "Fast bounding box"]); self.form.addRow("Method", self.method)
        self.auto = QCheckBox("Automatic angle"); self.auto.setChecked(True); self.form.addRow(self.auto)
        self.custom = QLineEdit("0, 90"); self.form.addRow("Custom angles °", self.custom)
        self.holes = QCheckBox("Nest inside letter holes"); self.holes.setChecked(True); self.form.addRow(self.holes)
        for t, f in (("Open DXF", self.open), ("From Workspace 2", lambda: self.load(source.letters)),
                     ("Nest", self.run), ("Fit", self.fit), ("Export DXF", self.export)):
            self.button(t, f)
        for s in (self.w, self.h, self.gap):
            s.setDecimals(3)
        self.unit.currentTextChanged.connect(self.convert)
        self.unit.currentTextChanged.connect(lambda _: self.sheets and self.run())
        for t, mode in (("Select / Drag", True), ("Pan", False)):
            self.button(t, lambda _=False, m=mode: self.canvas.setDragMode(
                self.canvas.DragMode.RubberBandDrag if m else self.canvas.DragMode.ScrollHandDrag))
        self.canvas.setDragMode(self.canvas.DragMode.RubberBandDrag)
        self.canvas.viewport().installEventFilter(self)
        self.canvas.scene().selectionChanged.connect(self.show_size)
        self.sheet.currentTextChanged.connect(lambda _: self.letters and self.run())

    def show_size(self):
        for it in self.canvas.scene().items():
            for child in it.childItems():
                it.scene().removeItem(child)
        for it in self.canvas.scene().selectedItems()[:30]:
            label = self.canvas.scene().addSimpleText(it.data(1))
            label.setBrush(QColor("#000000")); label.setFlag(label.GraphicsItemFlag.ItemIgnoresTransformations)
            c = it.path().boundingRect().center(); label.setPos(c); label.setParentItem(it)
        sizes = [it.data(1) for it in self.canvas.scene().selectedItems() if it.data(1)]
        if sizes:
            self.statusBar().showMessage("Selected size (W × H): " + ",  ".join(sizes))
            self.info.setText(self.summary + "\n\nSelected (W × H):\n" + "\n".join(sizes))
        else:
            self.info.setText(self.summary)

    def convert(self, name):
        for s in (self.w, self.h, self.gap):
            mm = s.value() * self.scale; s.setValue(mm / UNITS[name])
        self.scale = UNITS[name]

    def eventFilter(self, obj, e):
        if e.type() == QEvent.MouseButtonRelease:
            QTimer.singleShot(0, self.sync)
        return False

    def sync(self):
        for it in self.canvas.scene().selectedItems():
            if not it.pos().isNull():
                i, j = it.data(0)
                self.sheets[i][j] = affinity.translate(self.sheets[i][j], it.pos().x(), it.pos().y())
                it.setData(2, True)
                it.setPath(it.path().translated(it.pos())); it.setPos(0, 0)
        W, H = self.size(); flat = 0
        trees = [STRtree(s) for s in self.sheets]
        for it in self.canvas.scene().items():
            if it.data(0) is not None:
                i, j = it.data(0); p = self.sheets[i][j]
                bad = not box(0, 0, W, H).buffer(0.1).covers(p) or len(trees[i].query(p, predicate='intersects')) > 1
                it.setPen(pen("#ff4d4d" if bad else "#22d3ee", 1)); flat += bad
        if flat:
            self.statusBar().showMessage(f"{flat} parts overlap or are outside the sheet (red)", 5000)

    def load(self, letters):
        self.letters = list(letters); self.run()

    def size(self):
        return SHEETS[self.sheet.currentText()] or (self.w.value() * self.scale, self.h.value() * self.scale)

    def run(self):
        W, H = self.size()
        if not self.letters:
            self.info.setText("Pehle Open DXF ya From Workspace 2 dabayein."); return
        try:
            angles = range(0, 360, 30) if self.auto.isChecked() else [float(a) for a in self.custom.text().split(",")]
        except ValueError:
            self.info.setText("Custom angles aise likhein: 0, 45, 90"); return
        parts = self.letters * int(self.copies.value())
        gap, boxes, holes = self.gap.value() * self.scale, self.method.currentIndex() == 1, self.holes.isChecked()
        angles = (0, 90, 180, 270) if self.auto.isChecked() else list(angles)
        result = busy(self, "Nesting…", lambda tick: nest(parts, W, H, gap, angles, holes, boxes, tick))
        if result is None:
            return
        placed, skipped = result
        self.sheets = [[p for p, _ in s] for s in placed]
        sc = self.canvas.scene(); sc.clear()
        for i, group in enumerate(placed):
            dx = i * (W + 100)
            sc.addRect(dx, 0, W, H, pen("#ffd166", 1))
            for j, (p, index) in enumerate(group):
                it = sc.addPath(shape(affinity.translate(p, dx)), pen("#22d3ee", 1), QBrush(QColor(COLORS[index % len(COLORS)])))
                x0, y0, x1, y1 = parts[index].bounds
                text = f"{(x1 - x0) / self.scale:.2f} × {(y1 - y0) / self.scale:.2f} {self.unit.currentText()}"
                it.setData(1, text); it.setData(0, (i, j))
                it.setFlags(it.GraphicsItemFlag.ItemIsMovable | it.GraphicsItemFlag.ItemIsSelectable)
        used = sum(p.area for s in self.sheets for p in s)
        util = 100 * used / (W * H * len(self.sheets)) if self.sheets else 0
        self.info.setText(f"Sheets: {len(self.sheets)}\nParts placed: {sum(map(len, self.sheets))}\n"
                          f"Too big for sheet: {len(skipped)}\nMaterial used: {util:.0f}%")
        for k, s in enumerate(self.sheets):
            w = max(p.bounds[2] for p in s) / self.scale; h = max(p.bounds[3] for p in s) / self.scale
            self.info.setText(self.info.text() + f"\nSheet {k + 1} area used: {w:.1f} × {h:.1f} {self.unit.currentText()}")
        self.summary = self.info.text()
        self.fit()

    def export(self):
        name = self.ask_save() if self.sheets else ""
        if not name:
            return
        W, H = self.size()
        doc = ezdxf.new("R2000"); doc.header["$INSUNITS"] = 4; msp = doc.modelspace()
        doc.layers.add("SHEET", color=2); doc.layers.add("CUT", color=1)
        for i, parts in enumerate(self.sheets):
            dx = i * (W + 100)
            msp.add_lwpolyline(list(box(dx, 0, dx + W, H).exterior.coords), dxfattribs={"layer": "SHEET"})
            for p in parts:
                for ring in [p.exterior, *p.interiors]:
                    msp.add_lwpolyline([(x + dx, y) for x, y in ring.coords], close=True, dxfattribs={"layer": "CUT"})
        doc.saveas(name)
