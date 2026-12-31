"""Workspace 3: laser / CNC sheet nesting."""
import ezdxf
from shapely import affinity
from shapely.geometry import Polygon, box
from PySide6.QtWidgets import QComboBox
from .base import Workspace, shape
from .ui import pen

SHEETS = {"47x38 in": (1193.8, 965.2), "8x4 ft": (2438.4, 1219.2), "Custom": None}

def nest(parts, W, H, gap, contour=True):
    """Bottom-left fit in 4 rotations. Returns (sheets, parts that do not fit)."""
    sheets, skipped = [], []
    for part in sorted(parts, key=lambda p: -p.area):
        turns = []
        for a in (0, 90, 180, 270):
            r = affinity.rotate(part, a, origin=(0, 0))
            turns.append(affinity.translate(r, -r.bounds[0], -r.bounds[1]))
        turns = [t for t in turns if t.bounds[2] <= W - 2 * gap and t.bounds[3] <= H - 2 * gap]
        if not turns:
            skipped.append(part); continue
        for sheet in sheets + [[]]:
            xs, ys = {gap}, {gap}
            for q in sheet:
                for g in [q.exterior, *(q.interiors if contour else [])]:
                    a, b, c, d = g.bounds
                    xs.update((c + gap, a + gap)); ys.update((d + gap, b + gap))
            blocks = [q if contour else box(*q.bounds) for q in sheet]
            spot = None
            for y, x in ((y, x) for y in sorted(ys) for x in sorted(xs)):
                for t in turns:
                    if x + t.bounds[2] > W - gap or y + t.bounds[3] > H - gap:
                        continue
                    m = affinity.translate(t, x, y)
                    test = m if contour else box(*m.bounds)
                    if all(test.distance(q) >= gap - 1e-6 for q in blocks):
                        spot = m; break
                if spot:
                    break
            if spot:
                sheet.append(spot)
                if len(sheet) == 1:
                    sheets.append(sheet)
                break
    return sheets, skipped

class NestWS(Workspace):
    def __init__(self, source):
        super().__init__()
        self.source, self.sheets = source, []
        self.sheet = QComboBox(); self.sheet.addItems(SHEETS); self.form.addRow("Sheet", self.sheet)
        self.w = self.spin("Custom width mm", 1220, 50); self.h = self.spin("Custom height mm", 610, 50)
        self.gap = self.spin("Part gap mm", 5, 0.5, 100)
        self.copies = self.spin("Copies", 1, 1, 100); self.copies.setDecimals(0)
        self.method = QComboBox(); self.method.addItems(["Contour", "Fast bounding box"]); self.form.addRow("Method", self.method)
        for t, f in (("Open DXF", self.open), ("From Workspace 2", lambda: self.load(source.letters)),
                     ("Nest", self.run), ("Fit", self.fit), ("Export DXF", self.export)):
            self.button(t, f)

    def load(self, letters):
        self.letters = list(letters); self.run()

    def size(self):
        return SHEETS[self.sheet.currentText()] or (self.w.value(), self.h.value())

    def run(self):
        W, H = self.size()
        self.sheets, skipped = nest(self.letters * int(self.copies.value()), W, H,
                                    self.gap.value(), self.method.currentIndex() == 0)
        sc = self.canvas.scene(); sc.clear()
        for i, parts in enumerate(self.sheets):
            dx = i * (W + 100)
            sc.addRect(dx, 0, W, H, pen("#ffd166", 1))
            for p in parts:
                sc.addPath(shape(affinity.translate(p, dx)), pen("#22d3ee", 1))
        used = sum(p.area for s in self.sheets for p in s)
        util = 100 * used / (W * H * len(self.sheets)) if self.sheets else 0
        self.info.setText(f"Sheets: {len(self.sheets)}\nParts placed: {sum(map(len, self.sheets))}\n"
                          f"Too big for sheet: {len(skipped)}\nMaterial used: {util:.0f}%")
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
