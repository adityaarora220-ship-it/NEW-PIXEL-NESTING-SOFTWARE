"""Workspace 3: laser / CNC sheet nesting."""
import time
import ezdxf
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

def nest(parts, W, H, gap, contour=True, angles=range(0, 360, 30), in_holes=False, key=lambda p: -p.area):
    """Bottom-left fit in 4 rotations. Returns (sheets, parts that do not fit)."""
    sheets, skipped = [], []
    for part in sorted(parts, key=key):
        turns = []
        for a in angles:
            r = affinity.rotate(part, a, origin=(0, 0))
            r = affinity.translate(r, -r.bounds[0], -r.bounds[1])
            if all(r.symmetric_difference(o).area > 0.01 * r.area for o in turns):
                turns.append(r)
        turns = [t for t in turns if t.bounds[2] <= W - 2 * gap and t.bounds[3] <= H - 2 * gap]
        if not turns:
            skipped.append(part); continue
        for sheet in sheets + [[]]:
            xs = {gap + k * W / 12 for k in range(12)}; ys = {gap + k * H / 12 for k in range(12)}
            for q in sheet:
                for g in [q.exterior, *(q.interiors if contour and in_holes else [])]:
                    a, b, c, d = g.bounds
                    xs.update((c + gap, a + gap)); ys.update((d + gap, b + gap))
            blocks = [(q if in_holes else Polygon(q.exterior)) if contour else box(*q.bounds) for q in sheet]
            zones = []
            for q in blocks:
                z = q.simplify(0.3).buffer(gap + 0.3 - 1e-3, 4); shapely.prepare(z); zones.append((q.bounds, z))
            spot, score = None, (float("inf"), 0)
            for t in turns:
                tw, th = t.bounds[2], t.bounds[3]
                done = False
                for y in sorted(ys):
                    if done or y + th > H - gap or y + th > score[0]:
                        break
                    for x in sorted(xs):
                        if x + tw > W - gap:
                            break
                        near = [z for b, z in zones if not (b[0] >= x + tw + gap or b[2] <= x - gap
                                or b[1] >= y + th + gap or b[3] <= y - gap)]
                        m = affinity.translate(t, x, y)
                        test = m if contour else box(*m.bounds)
                        if not any(z.intersects(test) for z in near):
                            if (y + th, x) < score:
                                spot, score = m, (y + th, x)
                            done = True; break
            if spot:
                def free(m):
                    return (m.bounds[0] >= gap - 1e-6 and m.bounds[1] >= gap - 1e-6
                            and not any(z.intersects(m if contour else box(*m.bounds)) for _, z in zones))
                for step in (24, 6, 1.5):  # slide down and left into empty space
                    for dx, dy in ((0, -step), (-step, 0)):
                        while free(moved := affinity.translate(spot, dx, dy)):
                            spot = moved
                sheet.append(spot)
                if len(sheet) == 1:
                    sheets.append(sheet)
                break
    return sheets, skipped

def best_nest(parts, W, H, gap, contour, angles, in_holes, seconds=20):
    """Try several part orders and both fill directions; keep the least wasteful result."""
    def swap(p):  # mirror in and mirror out again, so letters are never mirrored in the result
        return affinity.affine_transform(p, [0, 1, 1, 0, 0, 0])
    keys = (lambda p: -p.area, lambda p: -max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]),
            lambda p: -(p.convex_hull.area))
    start, best = time.time(), None
    for key in keys:
        for turned in (False, True):
            if turned:
                sheets, skipped = nest([swap(p) for p in parts], H, W, gap, contour, [-a for a in angles], in_holes, key)
                sheets, skipped = [[swap(p) for p in s] for s in sheets], [swap(p) for p in skipped]
            else:
                sheets, skipped = nest(parts, W, H, gap, contour, angles, in_holes, key)
            last = sheets[-1] if sheets else []
            used = min(max((p.bounds[2] for p in last), default=0) * H,
                       max((p.bounds[3] for p in last), default=0) * W)
            score = (len(skipped), len(sheets), used)
            if best is None or score < best[0]:
                best = (score, sheets, skipped)
            if time.time() - start > seconds:
                return best[1], best[2]
    return best[1], best[2]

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

    def show_size(self):
        for it in self.canvas.scene().items():
            for child in it.childItems():
                child.setVisible(it.isSelected())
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
        for it in self.canvas.scene().items():
            if it.data(0) is not None:
                i, j = it.data(0); p = self.sheets[i][j]
                bad = not box(0, 0, W, H).covers(p) or any(k != j and p.intersects(q) for k, q in enumerate(self.sheets[i]))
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
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.sheets, skipped = best_nest(self.letters * int(self.copies.value()), W, H, self.gap.value() * self.scale,
                                        self.method.currentIndex() == 0, angles, self.holes.isChecked())
        finally:
            QApplication.restoreOverrideCursor()
        sc = self.canvas.scene(); sc.clear()
        for i, parts in enumerate(self.sheets):
            dx = i * (W + 100)
            sc.addRect(dx, 0, W, H, pen("#ffd166", 1))
            for j, p in enumerate(parts):
                it = sc.addPath(shape(affinity.translate(p, dx)), pen("#22d3ee", 1))
                key = min(self.letters, key=lambda l: abs(l.area - p.area) + abs(l.length - p.length))
                x0, y0, x1, y1 = key.bounds
                label = sc.addSimpleText(f"{(x1 - x0) / self.scale:.2f} × {(y1 - y0) / self.scale:.2f} {self.unit.currentText()}")
                label.setBrush(QColor("#ffd166")); label.setFlag(label.GraphicsItemFlag.ItemIgnoresTransformations)
                c = p.representative_point(); label.setPos(c.x + dx, c.y); label.setParentItem(it)
                it.setData(1, label.text()); label.setVisible(False)
                it.setData(0, (i, j)); it.setFlags(it.GraphicsItemFlag.ItemIsMovable | it.GraphicsItemFlag.ItemIsSelectable)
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
