"""Manual editing: Pan, Add, Move, Delete, Flip Chain, Undo/Redo, Auto-Arrange."""
import copy, math
from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence, QPen
from .engine import rewire

class Tools(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.mode, self.drag = win, "Pan", None
        self.undo_stack, self.redo_stack, self.selected = [], [], []
        bar = win.addToolBar("Edit"); group = QActionGroup(win)
        for name in ("Pan", "Add", "Move", "Delete", "Select Area"):
            a = QAction(name, win, checkable=True, checked=name == "Pan")
            a.triggered.connect(lambda _, n=name: self.set_mode(n))
            group.addAction(a); bar.addAction(a)
        for name, slot, key in (("Flip Chain", self.flip, None),
                ("Undo", lambda: self.step(self.undo_stack, self.redo_stack), QKeySequence.Undo),
                ("Redo", lambda: self.step(self.redo_stack, self.undo_stack), QKeySequence.Redo),
                ("Auto-Arrange", win.recompute, None), ("Delete Selected", self.delete_selected, None)):
            a = QAction(name, win); a.triggered.connect(slot)
            if key: a.setShortcut(key)
            bar.addAction(a)
        win.canvas.viewport().installEventFilter(self)

    def set_mode(self, name):
        self.mode, self.drag = name, None
        c = self.win.canvas
        c.setDragMode(c.DragMode.ScrollHandDrag if name == "Pan" else c.DragMode.NoDrag)

    def remember(self):
        if self.win.ports:
            self.undo_stack = self.undo_stack[-49:] + [copy.deepcopy(self.win.ports)]
            self.redo_stack.clear()

    def reset(self):
        self.undo_stack.clear(); self.redo_stack.clear()

    def step(self, source, target):
        if source:
            target.append(copy.deepcopy(self.win.ports))
            self.win.ports = source.pop(); self.win.draw()

    def flip(self):
        self.remember()
        for port in self.win.ports:
            port.pixels.reverse(); rewire(port, self.win.letters)
        self.win.draw()

    def nearest(self, p):
        found = [(math.dist(p, q[:2]), port, i) for port in self.win.ports
                 for i, q in enumerate(port.pixels)]
        return min(found, key=lambda t: t[0], default=None)

    def allowed(self, p, skip=None):
        """Manual edits are allowed anywhere inside a letter; close pixels only warn."""
        from shapely.geometry import Point
        w = self.win
        inside = any(l.covers(Point(p)) for l in w.letters)
        space = w.diameter.value() + w.gap.value() - 1e-6
        close = any(math.dist(p, q[:2]) < space for port in w.ports
                    for i, q in enumerate(port.pixels) if skip != (port.name, i))
        w.statusBar().showMessage("Outside the letter" if not inside else
                                  "Warning: too close to another pixel" if close else "Done", 4000)
        return inside

    def eventFilter(self, obj, e):
        left = e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick) and e.button() == Qt.LeftButton
        if not left or self.mode == "Pan" or not self.win.ports:
            return False
        if self.mode == "Select Area":
            self.select(e); return True
        s = self.win.canvas.mapToScene(e.position().toPoint()); p = (s.x(), s.y())
        hit = self.nearest(p); r = max(self.win.diameter.value() / 2, 14 / self.win.canvas.transform().m11())
        press = e.type() != QEvent.MouseButtonRelease
        if self.mode == "Move":
            if press:
                self.drag = hit if hit and hit[0] <= r else None
            elif self.drag:
                _, port, i = self.drag; self.drag = None
                if self.allowed(p, (port.name, i)):
                    self.remember(); port.pixels[i] = (*p, port.pixels[i][2])
                    self.changed(port)
        elif press and self.mode == "Delete" and hit and hit[0] <= r:
            self.remember(); hit[1].pixels.pop(hit[2]); self.changed(hit[1])
        elif press and self.mode == "Add" and self.allowed(p):
            self.remember()
            port, i = (hit[1], hit[2]) if hit else (self.win.ports[0], -1)
            port.pixels.insert(i + 1, (*p, False)); self.changed(port)
        return True

    def changed(self, port):
        rewire(port, self.win.letters); self.win.draw()

    def select(self, e):
        p = self.win.canvas.mapToScene(e.position().toPoint())
        if e.type() == QEvent.MouseButtonPress:
            self.drag = p; return
        if self.drag is None:
            return
        area = QRectF(self.drag, p).normalized(); self.drag = None
        self.win.draw()
        self.selected = [(port, i) for port in self.win.ports for i, q in enumerate(port.pixels)
                         if area.contains(q[0], q[1])]
        sc, r = self.win.canvas.scene(), self.win.diameter.value() / 2
        pen = QPen(QColor("#ffd166"), 2); pen.setCosmetic(True)
        sc.addRect(area, pen)
        for port, i in self.selected:
            x, y = port.pixels[i][:2]; sc.addEllipse(x - r, y - r, 2 * r, 2 * r, pen)
        n = len(self.selected)
        self.win.statusBar().showMessage(f"Area: {n} pixels, {n * self.win.watts.value():.1f} W")

    def delete_selected(self):
        if not self.selected:
            return
        self.remember()
        for port in self.win.ports:
            drop = {i for p, i in self.selected if p is port}
            port.pixels = [q for i, q in enumerate(port.pixels) if i not in drop]
            rewire(port, self.win.letters)
        self.win.draw()
