"""DXF import: flatten curves, join gaps, detect holes. All output is in mm."""
import math
import ezdxf
from ezdxf import path as ezpath
from shapely.geometry import LineString, Polygon
from shapely.ops import linemerge
from shapely.strtree import STRtree

UNITS = {"mm": 1.0, "cm": 10.0, "inch": 25.4, "m": 1000.0}
INSUNITS = {1: "inch", 4: "mm", 5: "cm", 6: "m"}

def _entities(layout):
    for e in layout:
        if e.dxftype() == "INSERT":
            yield from _entities(e.virtual_entities())
        else:
            yield e

def load_dxf(filename, unit="auto", gap=0.5):
    doc = ezdxf.readfile(filename)
    if unit == "auto":
        unit = INSUNITS.get(doc.header.get("$INSUNITS", 4), "mm")
    k = UNITS[unit]
    rings, open_lines, ends = [], [], []

    grid = {}
    def snap(p):
        cx, cy = int(p[0] // gap), int(p[1] // gap)
        for i in (cx - 1, cx, cx + 1):
            for j in (cy - 1, cy, cy + 1):
                for q in grid.get((i, j), ()):
                    if math.dist(p, q) <= gap:
                        return q
        grid.setdefault((cx, cy), []).append(p)
        return p

    for e in _entities(doc.modelspace()):
        try:
            p = ezpath.make_path(e)
        except TypeError:
            continue  # text, dimensions and other non-curves
        for sub in p.sub_paths():
            pts = [(v.x * k, v.y * k) for v in sub.flattening(0.2 / k)]
            if len(pts) < 2:
                continue
            if len(pts) > 3 and math.dist(pts[0], pts[-1]) <= gap:
                rings.append(pts)
            else:
                pts[0], pts[-1] = snap(pts[0]), snap(pts[-1])
                open_lines.append(LineString(pts))
    if open_lines:
        merged = linemerge(open_lines)
        for line in getattr(merged, "geoms", [merged]):
            c = list(line.coords)
            if len(c) > 3 and math.dist(c[0], c[-1]) <= gap:
                rings.append(c)
    return letters_from_rings(rings), unit

def letters_from_rings(rings):
    """Even nesting depth is a letter outline, odd depth is a hole."""
    polys = sorted((Polygon(r).buffer(0) for r in rings), key=lambda p: -p.area)
    polys = [p for p in polys if p.geom_type == "Polygon" and p.area > 1]
    parents = [[] for _ in polys]
    if polys:
        for i, j in STRtree(polys).query(polys, predicate="within").T.tolist():
            if j < i:
                parents[i].append(j)
    letters = []
    for i, p in enumerate(polys):
        if len(parents[i]) % 2 == 0:
            holes = [polys[j].exterior.coords for j in range(len(polys))
                     if i in parents[j] and len(parents[j]) == len(parents[i]) + 1]
            letters.append(Polygon(p.exterior.coords, holes))
    return sorted(letters, key=lambda p: p.bounds[0])
