"""Workspace 2: SMD module placement, count and power."""
import math
import ezdxf
from shapely import affinity
from shapely.geometry import Polygon, box
from shapely.prepared import prep
from PySide6.QtGui import QBrush, QColor, QPolygonF
from PySide6.QtCore import QPointF, QTimer
from PySide6.QtWidgets import QComboBox, QGraphicsItem, QGraphicsView
from .base import Workspace, shape
from .ui import pen

PRESETS = {"13x60mm 3-lens": (60, 13, 3, 0.72), "12x46mm 2-lens": (46, 12, 2, 0.48),
           "12x20mm 1-lens": (20, 12, 1, 0.24)}

def place_modules(poly, length, width, gap, margin):
    """Try angles 0-165 deg and keep the one that fits the most modules."""
    best = []
    for angle in range(0, 180, 15):
        turned = affinity.rotate(poly, -angle, origin=(0, 0))
        inner = turned.buffer(-margin)
        if inner.is_empty:
            break
        area, found = prep(inner), []
        x0, y0, x1, y1 = inner.bounds
        y = y0 + 0.01
        while y + width <= y1:
            x = x0 + 0.01
            while x + length <= x1:
                b = box(x, y, x + length, y + width)
                if area.covers(b):
                    found.append(affinity.rotate(b, angle, origin=(0, 0))); x += length + gap
                else:
                    x += 2
            y += width + gap
        if len(found) > len(best):
            best = found
    return best

class ModuleWS(Workspace):
    def __init__(self):
        super().__init__()
        self.items = []
        self.preset = QComboBox(); self.preset.addItems(PRESETS); self.form.addRow("Module", self.preset)
        self.gap = self.spin("Gap mm", 15, 1, 200)
        self.margin = self.spin("Wall margin mm", 5, 0, 100)
        self.watts = self.spin("Watts per module", 0.72, 0.01, 20)
        self.preset.currentTextChanged.connect(lambda n: self.watts.setValue(PRESETS[n][3]))
        for t, f in (("Open DXF", self.open), ("Place Modules", self.run), ("Select Area", lambda: self.mode(True)),
                     ("Pan", lambda: self.mode(False)), ("Delete Selected", self.delete), ("Fit", self.fit),
                     ("Export DXF", self.export)):
            self.button(t, f)
        self.timer = QTimer(self, interval=200, singleShot=True); self.timer.timeout.connect(self.check)
        self.canvas.scene().changed.connect(lambda _: self.timer.isActive() or self.timer.start())
        self.canvas.scene().selectionChanged.connect(self.check)

    def mode(self, select):
        V = QGraphicsView
        self.canvas.setDragMode(V.RubberBandDrag if select else V.ScrollHandDrag)

    def load(self, letters):
        self.letters = letters; self.run(); self.fit()

    def run(self):
        sc = self.canvas.scene(); self.items = []; sc.clear()
        length, width = PRESETS[self.preset.currentText()][:2]
        for poly in self.letters:
            sc.addPath(shape(poly), pen("#d0d6de", 1.5))
            for m in place_modules(poly, length, width, self.gap.value(), self.margin.value()):
                it = sc.addPolygon(QPolygonF([QPointF(*c) for c in m.exterior.coords]), pen("#22d3ee"))
                it.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable)
                self.items.append(it)
        self.check()

    def polygons(self):
        return [Polygon([(p.x(), p.y()) for p in it.mapToScene(it.polygon())]) for it in self.items]

    def check(self):
        polys = self.polygons(); bad = 0
        for i, (it, p) in enumerate(zip(self.items, polys)):
            wrong = (not any(l.buffer(0.05).covers(p) for l in self.letters)
                     or any(j != i and p.intersects(q) for j, q in enumerate(polys)))
            bad += wrong
            color = "#ff4d4d" if wrong else "#ffd166" if it.isSelected() else "#1f8a9e"
            if it.brush().color().name() != color or it.brush().style().value == 0:
                it.setBrush(QBrush(QColor(color)))
        n, sel = len(polys), sum(it.isSelected() for it in self.items)
        c = [p.centroid for p in polys]
        wire = 1.1 * sum(a.distance(b) for a, b in zip(c, c[1:])) / 1000
        w = n * self.watts.value()
        self.info.setText(f"Modules: {n}\nConflicts: {bad}\nLoad: {w:.1f} W / {w / 12:.1f} A\n"
                          f"12V PSU (+20%): {w * 1.2:.0f} W\nWire (approx.): {wire:.1f} m\n\n"
                          f"Selected: {sel} ({sel * self.watts.value():.1f} W)")

    def delete(self):
        for it in [i for i in self.items if i.isSelected()]:
            self.items.remove(it); self.canvas.scene().removeItem(it)
        self.check()

    def export(self):
        name = self.ask_save()
        if not name:
            return
        doc = ezdxf.new("R2000"); doc.header["$INSUNITS"] = 4; msp = doc.modelspace()
        for layer, polys in (("OUTLINE", self.letters), ("MODULES", self.polygons())):
            doc.layers.add(layer)
            for p in polys:
                for ring in [p.exterior, *p.interiors]:
                    msp.add_lwpolyline(list(ring.coords), close=True, dxfattribs={"layer": layer})
        doc.saveas(name)
