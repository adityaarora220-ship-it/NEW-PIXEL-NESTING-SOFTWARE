"""Move whole letters (outline + pixels), group / ungroup, and tidy the pixel series."""
import math
import shapely
from shapely import affinity
from shapely.geometry import Point, Polygon, box

def members(tools, index):
    return next((g for g in tools.groups if index in g), {index})

def mouse(tools, event_type, p, ctrl, press, release):
    win = tools.win
    if press:
        hit = next((i for i, l in enumerate(win.letters) if l.covers(Point(p))), None)
        if hit is None:
            hit = next((i for i, l in enumerate(win.letters) if Polygon(l.exterior).covers(Point(p))), None)
        if hit is not None:
            group = members(tools, hit)
            if ctrl:
                tools.chosen ^= group
            elif hit not in tools.chosen:
                tools.chosen = set(group)
        elif not ctrl:
            tools.chosen = set()
        tools.start, tools.on_letter = p, hit is not None
        show(tools)
    elif getattr(tools, "start", None):
        dx, dy = p[0] - tools.start[0], p[1] - tools.start[1]
        if not release:
            win.draw()
            show(tools, dx, dy) if tools.on_letter else show(tools, area=(tools.start, p))
            return
        tools.start = None
        if tools.on_letter and abs(dx) + abs(dy) > 0.5:
            move(tools, dx, dy)
        elif not tools.on_letter:
            area = box(min(p[0], p[0] - dx), min(p[1], p[1] - dy), max(p[0], p[0] - dx), max(p[1], p[1] - dy))
            for i, l in enumerate(win.letters):
                if area.area > 1 and l.intersects(area):
                    tools.chosen |= members(tools, i)
        win.draw(); show(tools)

def move(tools, dx, dy):
    win = tools.win
    tools.remember()
    rooms = [win.letters[i].buffer(0.5) for i in tools.chosen]
    for port in win.ports:
        port.pixels = [(x + dx, y + dy, b) if any(r.covers(Point(x, y)) for r in rooms) else (x, y, b)
                       for x, y, b in port.pixels]
    win.letters = [affinity.translate(l, dx, dy) if i in tools.chosen else l for i, l in enumerate(win.letters)]
    tools.rewire_all()

def show(tools, dx=0, dy=0, area=None):
    from .base import shape
    from .ui import pen
    sc = tools.win.canvas.scene()
    for i in tools.chosen:
        sc.addPath(shape(affinity.translate(tools.win.letters[i], dx, dy)), pen("#ffd166", 2.5))
    if area:
        (x0, y0), (x1, y1) = area
        sc.addRect(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0), pen("#ffd166", 1))
    tools.win.statusBar().showMessage(f"{len(tools.chosen)} letters selected (drag to move, Ctrl+G to group)")

def length(pts):
    return sum(math.dist(a[:2], b[:2]) for a, b in zip(pts, pts[1:]))

def smooth(pts):
    """Follow the current row (penalise turns), then 2-opt to remove crossings."""
    path, left = [pts[0]], list(pts[1:])
    heading = (0.0, 0.0)
    while left:
        x, y = path[-1][:2]
        def cost(q):
            d = math.dist((x, y), q[:2]) or 1e-6
            turn = 1 - ((q[0] - x) * heading[0] + (q[1] - y) * heading[1]) / d
            return d * (1 + 0.35 * turn)
        q = min(left, key=cost); left.remove(q)
        d = math.dist((x, y), q[:2]) or 1e-6
        heading = ((q[0] - x) / d, (q[1] - y) / d); path.append(q)
    for _ in range(6):
        better = False
        for i in range(1, len(path) - 1):
            a = path[i - 1][:2]
            for j in range(i + 1, len(path)):
                gain = math.dist(a, path[i][:2]) - math.dist(a, path[j][:2])
                if j + 1 < len(path):
                    d = path[j + 1][:2]
                    gain += math.dist(path[j][:2], d) - math.dist(path[i][:2], d)
                if gain > 0.5:
                    path[i:j + 1] = path[i:j + 1][::-1]; better = True
        if not better:
            break
    return path

def tidy(tools):
    """Re-order each letter's pixels, only where that shortens the wire. Positions stay."""
    win = tools.win
    rooms = [l.buffer(0.5) for l in win.letters]
    for r in rooms:
        shapely.prepare(r)
    for port in win.ports:
        out, block, owner = [], [], None
        for q in port.pixels + [None]:
            here = None if q is None else next((i for i, r in enumerate(rooms) if r.covers(Point(q[:2]))), -1)
            if block and here != owner:
                new = smooth(block)
                out += new if length(new) < length(block) - 1 else block
                block = []
            if q is not None:
                block.append(q); owner = here
        port.pixels = out
    tools.rewire_all()
