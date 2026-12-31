"""Workspace 2: module placement, per-letter wiring, add / move / delete / rotate."""
import math
import ezdxf
from shapely import affinity
from shapely.geometry import LineString, Point, box
from PySide6.QtCore import QEvent, QPointF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QGraphicsItem, QGraphicsView
from .base import Workspace, shape
from .ui import pen

PRESETS = {"13x60mm (3 lens)": (60, 13, 0.72, 3), "10x30mm (3 lens)": (30, 10, 0.36, 3),
           "63x63mm (4 lens)": (63, 63, 1.5, 4), "Custom": None}

def module(x, y, angle, length, width):
    b = box(x - length / 2, y - width / 2, x + length / 2, y + width / 2)
    return affinity.rotate(b, angle, origin=(x, y))

def wall_angle(poly, p):
    """Direction of the wall nearest to point p, in degrees."""
    ring = min([poly.exterior, *poly.interiors], key=lambda r: r.distance(Point(p)))
    s = ring.project(Point(p))
    a, b = ring.interpolate(max(s - 4, 0)), ring.interpolate(min(s + 4, ring.length))
    return math.degrees(math.atan2(b.y - a.y, b.x - a.x))

def place(poly, L, W, gap, margin, angle=None, row=None):
    """angle None = follow the letter stroke; else straight rows at that angle."""
    inner = poly.buffer(-margin)
    found = []
    row = gap if row is None else row
    def add(x, y, a):
        m = module(x, y, a, L, W)
        if inner.covers(m) and not any(module(x, y, a, L + 2 * gap - 0.2, W + 2 * row - 0.2).intersects(f[3]) for f in found):
            found.append((x, y, a, m))
    if inner.is_empty:
        return []
    if angle is None:
        for k in range(12):
            for depth in (W / 2 + 0.5 + k * (W + row),):
                area = inner.buffer(-depth)
                if area.is_empty:  # narrow stroke: use the deepest line that exists
                    area = inner.buffer(-W / 2 - 0.1)
                for part in getattr(area, "geoms", [area]):
                    if part.is_empty:
                        continue
                    for ring in [part.exterior, *part.interiors]:
                        s = 0.0
                        while s < ring.length:
                            a, b = ring.interpolate((s - L / 2) % ring.length), ring.interpolate((s + L / 2) % ring.length)
                            c = ring.interpolate(s)
                            add(c.x, c.y, math.degrees(math.atan2(b.y - a.y, b.x - a.x)))
                            s += 4
    else:
        turned = affinity.rotate(inner, -angle, origin=(0, 0))
        x0, y0, x1, y1 = turned.bounds
        y = y0 + W / 2 + 0.1
        while y < y1:
            x = x0 + L / 2 + 0.1
            while x < x1:
                c = affinity.rotate(Point(x, y), angle, origin=(0, 0))
                add(c.x, c.y, angle); x += 3
            y += W + row
    if angle is None:  # single-row strokes: also try the centre line and keep the better one
        lo, hi = 0.0, max(inner.bounds[2] - inner.bounds[0], inner.bounds[3] - inner.bounds[1])
        for _ in range(12):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if inner.buffer(-mid).is_empty else (mid, hi)
        if 2 * lo < 2 * W + row:
            side, found[:] = list(found), []
            core = inner.buffer(-max(lo - 0.6, 0))
            for part in getattr(core, "geoms", [core]):
                if not part.is_empty:
                    ring, s = part.exterior, 0.0
                    while s < ring.length:
                        a, b = ring.interpolate((s - L / 2) % ring.length), ring.interpolate((s + L / 2) % ring.length)
                        c = ring.interpolate(s)
                        add(c.x, c.y, math.degrees(math.atan2(b.y - a.y, b.x - a.x))); s += 4
            if len(side) > len(found):
                found[:] = side
    return [f[:3] for f in found]

def chain(mods):
    """Nearest-neighbour wiring order."""
    left = sorted(mods, key=lambda m: (m[0], m[1]))
    out = left[:1]; left = left[1:]
    while left:
        n = min(left, key=lambda m: math.dist(m[:2], out[-1][:2]))
        left.remove(n); out.append(n)
    return out

class ModuleWS(Workspace):
    def __init__(self):
        super().__init__()
        self.mods, self.history, self.tool, self.picked = [], [], "Pan", None
        self.preset = QComboBox(); self.preset.addItems(PRESETS); self.form.addRow("Module", self.preset)
        self.len = self.spin("Length mm", 60, 3, 500); self.wid = self.spin("Width mm", 13, 3, 500)
        self.watts = self.spin("Watts per module", 0.72, 0.01, 50)
        self.lens = self.spin("Lenses per module", 3, 1, 12); self.lens.setDecimals(0)
        self.gap = self.spin("Module spacing mm", 10, 1, 500); self.row = self.spin("Row spacing mm", 10, 1, 500); self.margin = self.spin("Wall margin mm", 5, 0, 100)
        self.auto = QCheckBox("Automatic angle"); self.auto.setChecked(True); self.form.addRow(self.auto)
        self.angle = self.spin("Custom angle °", 0, -180, 180)
        self.preset.currentTextChanged.connect(self.pick_preset)
        self.button("Open DXF", self.open); self.button("Place Modules", self.run)
        for t in ("Pan", "Add", "Delete", "Select"):
            self.button(t, lambda _=False, n=t: self.set_tool(n))
        for t, f in (("Rotate Selected", self.rotate), ("Delete Selected", self.delete_selected),
                     ("Undo", self.undo), ("Fit", self.fit), ("Export DXF", self.export)):
            self.button(t, f)
        self.canvas.viewport().installEventFilter(self); self.set_tool("Select")

    def pick_preset(self, name):
        if PRESETS[name]:
            for s, v in zip((self.len, self.wid, self.watts, self.lens), PRESETS[name]):
                s.setValue(v)

    def set_tool(self, name):
        self.tool = name; V = QGraphicsView
        self.canvas.setDragMode({"Pan": V.ScrollHandDrag, "Select": V.RubberBandDrag}.get(name, V.NoDrag))
        self.statusBar().showMessage(f"Tool: {name}")

    def load(self, letters):
        self.letters = letters; self.run(); self.fit()

    def run(self):
        L, W = self.len.value(), self.wid.value()
        angle = None if self.auto.isChecked() else self.angle.value()
        self.history.clear()
        self.mods = [chain(place(p, L, W, self.gap.value(), self.margin.value(), angle, self.row.value())) for p in self.letters]
        self.draw()

    def draw(self):
        sc = self.canvas.scene(); sc.clear()
        L, W = self.len.value(), self.wid.value()
        shapes = [[module(*m, L, W) for m in group] for group in self.mods]
        flat = [s for g in shapes for s in g]
        bad = n = 0
        empty = sum(not g for g in self.mods)
        for i, (letter, group) in enumerate(zip(self.letters, self.mods)):
            sc.addPath(shape(letter), pen("#d0d6de", 1.5))
            for a, b in zip(group, group[1:]):
                sc.addLine(a[0], a[1], b[0], b[1], pen("#ff6b61", 1))
            for j, m in enumerate(group):
                s = shapes[i][j]; n += 1
                wrong = not letter.buffer(0.1).covers(s) or any(o is not s and s.intersects(o) for o in flat)
                bad += wrong
                it = sc.addPolygon(QPolygonF([QPointF(*c) for c in s.exterior.coords]), pen("#22d3ee"),
                                   QBrush(QColor("#ff4d4d" if wrong else "#1f8a9e")))
                it.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable); it.setData(0, (i, j))
                count = int(self.lens.value()); cols = 2 if count == 4 else count; rows = count // cols
                r = 0.3 * min(L / cols, W / rows)
                for k in range(count):
                    dot = Point(m[0] - L / 2 + L * (k % cols + 0.5) / cols, m[1] - W / 2 + W * (k // cols + 0.5) / rows)
                    dot = affinity.rotate(dot, m[2], origin=(m[0], m[1]))
                    sc.addEllipse(dot.x - r, dot.y - r, 2 * r, 2 * r, pen("#ffffff", 1), QBrush(QColor("#fff3b0"))).setParentItem(it)
                t = sc.addSimpleText(str(j + 1)); t.setBrush(QColor("white"))
                t.setFlag(QGraphicsItem.ItemIgnoresTransformations); t.setPos(m[0], m[1]); t.setParentItem(it)
        w = n * self.watts.value()
        wire = 1.1 * sum(math.dist(a[:2], b[:2]) for g in self.mods for a, b in zip(g, g[1:])) / 1000
        self.info.setText(f"Modules: {n}\nLenses: {n * int(self.lens.value())}\nConflicts: {bad}\nLetters with no module: {empty}\n"
                          f"Load: {w:.1f} W / {w / 12:.1f} A\n12V PSU (+20%): {w * 1.2:.0f} W\nWire: {wire:.1f} m\n\n"
                          + "\n".join(f"Letter {i + 1}: {len(g)}" for i, g in enumerate(self.mods)))

    def save_state(self):
        self.history = self.history[-49:] + [[list(g) for g in self.mods]]

    def undo(self):
        if self.history:
            self.mods = self.history.pop(); self.draw()

    def nearest(self, p):
        found = [(math.dist(p, m[:2]), i, j) for i, g in enumerate(self.mods) for j, m in enumerate(g)]
        best = min(found, default=None)
        reach = max(self.len.value() / 2, 14 / self.canvas.transform().m11())
        return best[1:] if best and best[0] <= reach else None

    def eventFilter(self, obj, e):
        press = e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick)
        release = e.type() == QEvent.MouseButtonRelease
        if self.tool == "Select" and release:
            QTimer.singleShot(0, self.sync)
        if self.tool not in ("Add", "Delete") or not press or e.button() != Qt.LeftButton:
            return False
        s = self.canvas.mapToScene(e.position().toPoint()); p = (s.x(), s.y())
        if self.tool == "Add":
            for i, letter in enumerate(self.letters):
                if letter.covers(Point(p)):
                    a = wall_angle(letter, p) if self.auto.isChecked() else self.angle.value()
                    self.save_state(); self.mods[i].append((*p, a)); self.draw()
                    break
        elif hit := self.nearest(p):
            self.save_state(); self.mods[hit[0]].pop(hit[1]); self.draw()
        return True

    def sync(self):
        """Store dragged positions; all selected modules move together."""
        moved = [it for it in self.canvas.scene().selectedItems() if not it.pos().isNull()]
        if not moved:
            return
        self.save_state(); keep = []
        for it in moved:
            i, j = it.data(0); x, y, a = self.mods[i][j]
            self.mods[i][j] = (x + it.pos().x(), y + it.pos().y(), a); keep.append((i, j))
        self.draw()
        for it in self.canvas.scene().items():
            if it.data(0) in keep:
                it.setSelected(True)

    def selection(self):
        return [it.data(0) for it in self.canvas.scene().selectedItems()]

    def rotate(self):
        sel = self.selection()
        if sel:
            self.save_state()
            for i, j in sel:
                self.mods[i][j] = (*self.mods[i][j][:2], self.angle.value())
            self.draw()

    def delete_selected(self):
        sel = set(self.selection())
        if sel:
            self.save_state()
            self.mods = [[m for j, m in enumerate(g) if (i, j) not in sel] for i, g in enumerate(self.mods)]
            self.draw()

    def export(self):
        name = self.ask_save()
        if not name:
            return
        doc = ezdxf.new("R2000"); doc.header["$INSUNITS"] = 4; msp = doc.modelspace()
        for layer in ("OUTLINE", "MODULES", "WIRES"):
            doc.layers.add(layer)
        for p, g in zip(self.letters, self.mods):
            for ring in [p.exterior, *p.interiors]:
                msp.add_lwpolyline(list(ring.coords), close=True, dxfattribs={"layer": "OUTLINE"})
            for m in g:
                msp.add_lwpolyline(list(module(*m, self.len.value(), self.wid.value()).exterior.coords), dxfattribs={"layer": "MODULES"})
            if len(g) > 1:
                msp.add_lwpolyline([m[:2] for m in g], dxfattribs={"layer": "WIRES"})
        doc.saveas(name)
