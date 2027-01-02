"""Manual editing: Pan, Add, Move, Delete, Flip Chain, Undo/Redo, Auto-Arrange."""
import copy, math
from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence, QPen
from shapely.geometry import box as rect
from .engine import rewire
from . import arrange

class Tools(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.mode, self.drag = win, "Pan", None
        self.undo_stack, self.redo_stack, self.selected = [], [], []
        bar = win.addToolBar("Edit"); group = QActionGroup(win)
        for name in ("Pan", "Add", "Delete", "Select", "Move Letters"):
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
        self.modes, self.full, self.chosen, self.grab = {}, set(), set(), None
        win.addToolBarBreak(); row = win.addToolBar("Letters")
        for text, mode in (("Inner + Outer", "Both"), ("Outer Only", "Outer"), ("Inner Only", "Inner"), ("Full Fill", "Full")):
            a = QAction(f"Selected letters: {text}" if mode == "Both" else text, win)
            a.triggered.connect(lambda _=False, m=mode: self.fill(m)); row.addAction(a)
        self.groups = []
        for text, slot, key in (("Group", self.group, "Ctrl+G"), ("Ungroup", self.ungroup, "Ctrl+U"),
                                ("Select All Letters", self.all_letters, "Ctrl+A"), ("Tidy Series", self.tidy, None)):
            a = QAction(text, win); a.triggered.connect(slot)
            if key:
                a.setShortcut(QKeySequence(key))
            row.addAction(a)
        win.canvas.viewport().installEventFilter(self)

    def set_mode(self, name):
        self.mode, self.drag = name, None
        c = self.win.canvas
        c.setDragMode(c.DragMode.ScrollHandDrag if name == "Pan" else c.DragMode.NoDrag)

    def remember(self):
        if self.win.ports:
            self.undo_stack = self.undo_stack[-49:] + [(copy.deepcopy(self.win.ports), list(self.win.letters))]
            self.redo_stack.clear()

    def reset(self):
        self.undo_stack.clear(); self.redo_stack.clear()
        self.modes.clear(); self.full.clear(); self.chosen.clear(); self.groups.clear()

    def step(self, source, target):
        if source:
            target.append((copy.deepcopy(self.win.ports), list(self.win.letters)))
            self.win.ports, self.win.letters = source.pop(); self.win.draw()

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
        move = e.type() == QEvent.MouseMove and (
            (self.mode == "Select" and self.drag is not None)
            or (self.mode == "Move Letters" and getattr(self, "start", None) is not None))
        if not (left or move) or self.mode == "Pan" or not self.win.ports:
            return False
        if self.mode == "Move Letters":
            s = self.win.canvas.mapToScene(e.position().toPoint())
            arrange.mouse(self, e.type(), (s.x(), s.y()), bool(e.modifiers() & Qt.ControlModifier),
                          e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick),
                          e.type() == QEvent.MouseButtonRelease)
            return True
        if self.mode == "Select":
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
        if e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            hit = self.nearest((p.x(), p.y()))
            reach = max(self.win.diameter.value() / 2, 10 / self.win.canvas.transform().m11())
            self.drag, self.grab = p, None
            if hit and hit[0] <= reach:
                if not any(q is hit[1] and i == hit[2] for q, i in self.selected):
                    self.selected = [(hit[1], hit[2])]
                self.grab = p
            return
        if self.drag is None:
            return
        if e.type() == QEvent.MouseMove:
            self.win.draw_keep(self.selected)
            if self.grab:
                self.mark(p.x() - self.grab.x(), p.y() - self.grab.y())
            else:
                self.box(QRectF(self.drag, p).normalized())
            return
        if self.grab:
            dx, dy = p.x() - self.grab.x(), p.y() - self.grab.y()
            if abs(dx) + abs(dy) > 0.5:
                self.remember()
                for port, i in self.selected:
                    x, y, b = port.pixels[i]; port.pixels[i] = (x + dx, y + dy, b)
                for port in self.win.ports:
                    rewire(port, self.win.letters)
        else:
            area = QRectF(self.drag, p).normalized()
            self.selected = [(port, i) for port in self.win.ports for i, q in enumerate(port.pixels)
                             if area.contains(q[0], q[1])]
            hitbox = rect(area.left(), area.top(), area.right() + 0.1, area.bottom() + 0.1)
            self.chosen = {i for i, l in enumerate(self.win.letters) if l.intersects(hitbox)}
        self.drag = self.grab = None
        self.win.draw_keep(self.selected); self.mark()
        n = len(self.selected)
        self.win.statusBar().showMessage(
            f"Selected {n} pixels ({n * self.win.watts.value():.1f} W), {len(self.chosen)} letters")

    def box(self, area):
        pen = QPen(QColor("#ffd166"), 1); pen.setCosmetic(True)
        self.win.canvas.scene().addRect(area, pen)

    def mark(self, dx=0, dy=0):
        sc, r = self.win.canvas.scene(), self.win.diameter.value() / 2
        pen = QPen(QColor("#ffd166"), 2); pen.setCosmetic(True)
        for port, i in self.selected:
            x, y = port.pixels[i][:2]; sc.addEllipse(x + dx - r, y + dy - r, 2 * r, 2 * r, pen)

    def fill(self, mode):
        targets = self.chosen or set(range(len(self.win.letters)))
        if mode == "Full":
            self.full |= targets
        for i in targets:
            if mode != "Full":
                self.modes[i] = mode; self.full.discard(i)
        before = sum(len(p.pixels) for p in self.win.ports)
        self.win.recompute()
        after = sum(len(p.pixels) for p in self.win.ports)
        self.win.statusBar().showMessage(f"{len(targets)} letters: {before} -> {after} pixels. "
            "No change means no more pixels fit at this diameter / gap / margin.", 8000)

    def delete_selected(self):
        if not self.selected:
            return
        self.remember()
        for port in self.win.ports:
            drop = {i for p, i in self.selected if p is port}
            port.pixels = [q for i, q in enumerate(port.pixels) if i not in drop]
            rewire(port, self.win.letters)
        self.win.draw()

    def rewire_all(self):
        for port in self.win.ports:
            rewire(port, self.win.letters)

    def group(self):
        if len(self.chosen) > 1:
            self.groups = [g - self.chosen for g in self.groups if g - self.chosen] + [set(self.chosen)]
            self.win.statusBar().showMessage(f"Grouped {len(self.chosen)} letters", 4000)

    def ungroup(self):
        self.groups = [g for g in self.groups if not g & self.chosen]
        self.win.statusBar().showMessage("Ungrouped", 4000)

    def all_letters(self):
        self.set_mode("Move Letters"); self.chosen = set(range(len(self.win.letters)))
        self.win.draw(); arrange.show(self)

    def tidy(self):
        if self.win.ports:
            self.remember(); arrange.tidy(self); self.win.draw()
