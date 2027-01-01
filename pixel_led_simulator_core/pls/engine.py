"""Contour-offset placement, conflict filter and hole-safe ring-by-ring router."""
import heapq, math
from dataclasses import dataclass, field
import shapely
from shapely.geometry import LineString, Point
from shapely.geometry.polygon import orient

@dataclass
class Config:
    diameter: float = 12.0
    margin: float = 3.0
    min_gap: float = 3.0
    pitch: float = 25.0
    fill_gap: float = 2.0
    clockwise: bool = True
    dual: bool = False
    modes: dict = None  # letter index -> Outer / Inner / Both
    full: set = None    # letter indexes to pack completely
    row: float = 0.0   # row spacing, 0 = same as pitch

@dataclass
class Port:
    name: str
    pixels: list = field(default_factory=list)  # (x, y, is_border)
    wires: list = field(default_factory=list)   # polylines between pixels

class Grid:
    def __init__(self, cell):
        self.cell, self.data = cell, {}
    def free(self, p, dist):
        cx, cy = int(p[0] // self.cell), int(p[1] // self.cell)
        n = math.ceil(dist / self.cell)
        return all(math.dist(p, q) >= dist - 1e-6
                   for i in range(cx - n, cx + n + 1)
                   for j in range(cy - n, cy + n + 1)
                   for q in self.data.get((i, j), []))
    def add(self, p):
        key = (int(p[0] // self.cell), int(p[1] // self.cell))
        self.data.setdefault(key, []).append(p)

def rings_of(geom, clockwise):
    for part in getattr(geom, "geoms", [geom]):
        if part.is_empty or part.geom_type != "Polygon":
            continue
        part = orient(part, -1.0 if clockwise else 1.0)
        yield part.exterior
        yield from part.interiors

def place(poly, cfg, full=False):
    """Return levels of rings; level 0 is the outer border."""
    space = cfg.diameter + cfg.min_gap
    pitch = max(cfg.pitch, space)
    grid, border, levels = Grid(space), Grid(space), []
    offset = cfg.margin + cfg.diameter / 2
    while True:
        region = poly.buffer(-offset, join_style=2, mitre_limit=2.0)
        if region.is_empty:
            break
        level = []
        for ring in rings_of(region, cfg.clockwise):
            n = max(1, int(ring.length // pitch))
            kept = []
            for i in range(n):
                pt = ring.interpolate(i * ring.length / n)
                p = (pt.x, pt.y)
                # inner pixels also keep fill_gap away from the border
                if grid.free(p, space) and (not levels or border.free(p, space + cfg.fill_gap)):
                    grid.add(p)
                    if not levels:
                        border.add(p)
                    kept.append(p)
            if kept:
                level.append(kept)
        levels.append(level)
        offset += (max(cfg.row, space) if cfg.row else pitch) + (cfg.fill_gap if len(levels) == 1 else 0)
    if full:  # pack every free spot that respects the minimum spacing
        extra, offset = [], cfg.margin + cfg.diameter / 2
        while not (region := poly.buffer(-offset, join_style=2, mitre_limit=2.0)).is_empty:
            for ring in rings_of(region, cfg.clockwise):
                kept = []
                for i in range(int(ring.length // 2)):
                    pt = ring.interpolate(i * 2.0)
                    if grid.free((pt.x, pt.y), space):
                        grid.add((pt.x, pt.y)); kept.append((pt.x, pt.y))
                if kept:
                    extra.append(kept)
            offset += 1.5
        levels = levels or [[]]
        levels.append(extra)
    return levels

def safe_path(poly, area, nodes, a, b):
    """Straight wire if inside the letter, else shortest route bending around holes."""
    if area.covers(LineString([a, b])):
        return [a, b]
    pts = [a, b] + nodes
    best, queue = {0: 0.0}, [(0.0, 0, [0])]
    while queue:
        d, i, trail = heapq.heappop(queue)
        if i == 1:
            return [pts[t] for t in trail]
        if d > best[i]:
            continue
        for j in range(1, len(pts)):
            nd = d + math.dist(pts[i], pts[j])
            if nd < best.get(j, math.inf) and area.covers(LineString([pts[i], pts[j]])):
                best[j] = nd
                heapq.heappush(queue, (nd, j, trail + [j]))
    return [a, b]

def _route(port, poly, levels, border, cursor):
    """Ring by ring; for inner fill keep whichever ring order needs less wire."""
    orders = [levels] if border else [levels, [[r for level in levels for r in level]]]
    tries = []
    for order in orders:
        trial = Port(port.name, list(port.pixels), list(port.wires))
        _walk(trial, poly, order, border, cursor)
        tries.append(trial)
    best = min(tries, key=lambda t: sum(LineString(w).length for w in t.wires if len(w) > 1))
    port.pixels, port.wires = best.pixels, best.wires

def _walk(port, poly, levels, border, cursor):
    area = poly.buffer(0.05)
    inner = poly.buffer(-1.0, join_style=2).simplify(0.8)
    nodes = [c for r in rings_of(inner, False) for c in list(r.coords)[:-1]]
    previous = None
    for level in levels:
        todo = list(level)
        while todo:
            ref = previous or cursor
            ri, pi = min(((r, i) for r in range(len(todo)) for i in range(len(todo[r]))),
                         key=lambda t: math.dist(ref, todo[t[0]][t[1]]))
            ring = todo.pop(ri)
            for p in ring[pi:] + ring[:pi]:
                if port.pixels:
                    last = port.pixels[-1][:2]
                    # a jump between separate letters is a plain jumper wire
                    port.wires.append([last, p] if previous is None
                                      else safe_path(poly, area, nodes, last, p))
                port.pixels.append((p[0], p[1], border))
                previous = p

def layout(letters, cfg):
    p1, p2 = Port("P1"), Port("P2")
    for index, poly in enumerate(letters):
        shapely.prepare(poly)
        levels = place(poly, cfg, index in (cfg.full or ()))
        if not levels:
            continue
        mode = (cfg.modes or {}).get(index, "Both")
        if mode == "Outer":
            levels = levels[:1]
        elif mode == "Inner":
            levels = [[]] + levels[1:]
        corner = poly.bounds[:2]
        _route(p1, poly, levels[:1], True, corner)
        if cfg.dual:
            _route(p2, poly, levels[1:], False, corner)
        else:
            start = p1.pixels[-1][:2] if p1.pixels else corner
            _route_inner_single(p1, poly, levels[1:], start)
    return [p1, p2] if cfg.dual else [p1]

def _route_inner_single(port, poly, levels, start):
    if not any(levels):
        return
    part = Port(port.name)
    _route(part, poly, levels, False, start)
    area = poly.buffer(0.05)
    inner = poly.buffer(-1.0, join_style=2).simplify(0.8)
    nodes = [c for r in rings_of(inner, False) for c in list(r.coords)[:-1]]
    if not part.pixels:
        return
    if port.pixels:
        port.wires.append(safe_path(poly, area, nodes, start, part.pixels[0][:2]))
    port.pixels += part.pixels
    port.wires += part.wires

def stats(ports, watts_per_pixel, volts):
    total = sum(len(p.pixels) for p in ports)
    limit = 512 if len(ports) == 2 else 1024
    watts = total * watts_per_pixel
    return {"total": total, "watts": watts, "amps": watts / volts,
            "psu_watts": watts * 1.2, "volts": volts,
            "ports": [(p.name, len(p.pixels), 100 * len(p.pixels) / limit) for p in ports]}

def rewire(port, letters):
    """Rebuild wires after manual edits; wires inside a letter bend around holes."""
    cache = []
    for poly in letters:
        shapely.prepare(poly)
        inner = poly.buffer(-1.0, join_style=2).simplify(0.8)
        cache.append((poly, poly.buffer(0.05),
                      [c for r in rings_of(inner, False) for c in list(r.coords)[:-1]]))
    port.wires = []
    for a, b in zip(port.pixels, port.pixels[1:]):
        a, b = a[:2], b[:2]
        home = next((c for c in cache if c[1].covers(Point(a)) and c[1].covers(Point(b))), None)
        port.wires.append(safe_path(home[0], home[1], home[2], a, b) if home else [a, b])
