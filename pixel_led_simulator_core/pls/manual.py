"""Workspace 4: manual pixel mapping over a JPG / PNG."""
import math
from types import SimpleNamespace
from shapely.geometry import box
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QBrush, QColor, QKeySequence, QPixmap, QTransform
from PySide6.QtWidgets import QFileDialog
from .base import Workspace
from .exporters import export_dxf
from .ui import pen

COLORS = ["#ff6b61", "#22d3ee", "#ffd166", "#80ed99", "#c77dff", "#ff9f1c", "#4d96ff", "#f72585"]

class ManualWS(Workspace):
    def __init__(self):
        super().__init__()
        self.ports, self.history, self.image, self.tool, self.drag = [[]], [], None, "Draw", None
        self.width = self.spin("Image real width mm", 1000, 10, 100000)
        self.pitch = self.spin("LED spacing mm", 25, 3, 500)
        self.size = self.spin("LED diameter mm", 12, 2, 100)
        self.port = self.spin("Port", 1, 1, 8); self.port.setDecimals(0)
        self.width.valueChanged.connect(lambda _: self.draw())
        self.port.valueChanged.connect(lambda _: self.draw())
        self.button("Open Image", self.open_image)
        for t in ("Draw", "Move", "Delete", "Pan"):
            self.button(t, lambda _=False, n=t: self.set_tool(n))
        self.button("Undo", self.undo).setShortcut(QKeySequence.Undo)
        self.button("Fit", self.fit); self.button("Export LEDEdit DXF", self.export)
        self.set_tool("Draw"); self.canvas.viewport().installEventFilter(self)
        self.info.setText("Open a JPG, set its real width, then click (single LED) or drag (a row of LEDs).")

    def set_tool(self, name):
        self.tool = name
        V = self.canvas.DragMode
        self.canvas.setDragMode(V.ScrollHandDrag if name == "Pan" else V.NoDrag)
        self.statusBar().showMessage(f"Tool: {name}")

    def open_image(self):
        name = QFileDialog.getOpenFileName(self, "Open image", "", "Images (*.jpg *.jpeg *.png *.bmp)")[0]
        if name and not QPixmap(name).isNull():
            self.image = QPixmap(name); self.draw(); self.fit()

    def current(self):
        while len(self.ports) < int(self.port.value()):
            self.ports.append([])
        return self.ports[int(self.port.value()) - 1]

    def draw(self):
        sc = self.canvas.scene(); sc.clear()
        if self.image:
            k = self.width.value() / self.image.width()
            item = sc.addPixmap(self.image); item.setOpacity(0.6)
            item.setTransform(QTransform(k, 0, 0, -k, 0, self.image.height() * k))
        r = self.size.value() / 2
        for n, pts in enumerate(self.ports):
            color = COLORS[n]
            for a, b in zip(pts, pts[1:]):
                sc.addLine(*a, *b, pen(color, 1))
            for i, (x, y) in enumerate(pts):
                sc.addEllipse(x - r, y - r, 2 * r, 2 * r, pen(color, 1), QBrush(QColor(color)))
                if i in (0, len(pts) - 1):
                    t = sc.addSimpleText(f"P{n + 1} {'START' if i == 0 else 'END'}"); t.setBrush(QColor("#ffffff"))
                    t.setFlag(t.GraphicsItemFlag.ItemIgnoresTransformations); t.setPos(x, y)
        total = sum(map(len, self.ports))
        self.info.setText("\n".join([f"P{n + 1}: {len(p)} px" for n, p in enumerate(self.ports)] + [f"Total: {total} px"]))

    def save_state(self):
        self.history = self.history[-49:] + [[list(p) for p in self.ports]]

    def undo(self):
        if self.history:
            self.ports = self.history.pop(); self.draw()

    def eventFilter(self, obj, e):
        kind = e.type()
        press = kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick)
        move = kind == QEvent.MouseMove and self.drag is not None
        release = kind == QEvent.MouseButtonRelease
        if self.tool == "Pan" or not (press or move or release) or (not move and e.button() != Qt.LeftButton):
            return False
        s = self.canvas.mapToScene(e.position().toPoint()); p = (s.x(), s.y())
        pts = self.current()
        reach = max(self.size.value() / 2, 10 / self.canvas.transform().m11())
        near = min(range(len(pts)), key=lambda i: math.dist(p, pts[i]), default=None)
        hit = near is not None and math.dist(p, pts[near]) <= reach
        if press:
            if self.tool == "Draw":
                self.save_state(); pts.append(p); self.drag = True
            elif hit:
                self.save_state()
                if self.tool == "Delete":
                    pts.pop(near)
                else:
                    self.drag = near
            self.draw()
        elif move:
            if self.tool == "Draw":
                step = self.pitch.value()
                while (d := math.dist(p, pts[-1])) >= step:
                    x, y = pts[-1]; pts.append((x + (p[0] - x) * step / d, y + (p[1] - y) * step / d))
            elif self.tool == "Move":
                pts[self.drag] = p
            self.draw()
        else:
            self.drag = None
        return True

    def export(self):
        ports = [SimpleNamespace(name=f"P{n + 1}", pixels=[(x, y, False) for x, y in p])
                 for n, p in enumerate(self.ports) if p]
        name = self.ask_save() if ports else ""
        if name:
            xs = [q[0] for p in ports for q in p.pixels]; ys = [q[1] for p in ports for q in p.pixels]
            export_dxf(name, [box(min(xs), min(ys), max(xs) + 1, max(ys) + 1)], ports, self.size.value() / 2)
