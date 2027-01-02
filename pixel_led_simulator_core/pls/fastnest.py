"""Fast raster nesting: sheet rows are integer bit masks, so one test covers a whole row."""
import math
import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import Polygon, box

def runs(geom, cell, pad, cols, rows):
    """Covered cells as (row, first column, count)."""
    xs = (np.arange(cols) - pad + 0.5) * cell
    ys = (np.arange(rows) - pad + 0.5) * cell
    grid = shapely.contains_xy(geom, *np.meshgrid(xs, ys))
    edges = np.diff(np.pad(grid.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    r, start = np.nonzero(edges == 1)
    end = np.nonzero(edges == -1)[1]
    return list(zip(r.tolist(), start.tolist(), (end - start).tolist()))

def nest(parts, W, H, gap, angles, in_holes=True, boxes=False, tick=lambda i, n: None):
    cell = max(1.0, max(W, H) / 1200)
    slack = cell * 0.72
    pad = int(math.ceil((gap + slack) / cell)) + 1
    low = int(math.ceil(gap / cell))
    cache, sheets, skipped = {}, [], []

    def variants(part):
        x0, y0, x1, y1 = part.bounds
        base = affinity.translate(part, -x0, -y0)
        c = base.centroid
        key = (round(part.area), round(part.length), round(x1 - x0, 1), round(y1 - y0, 1), round(c.x), round(c.y))
        if key not in cache:
            out, seen = [], set()
            for angle in angles:
                t = affinity.rotate(base, angle, origin=(0, 0))
                t = affinity.translate(t, -t.bounds[0], -t.bounds[1])
                w, h = t.bounds[2], t.bounds[3]
                if w > W - 2 * gap or h > H - 2 * gap:
                    continue
                solid = box(*t.bounds) if boxes else t if in_holes else Polygon(t.exterior)
                cols, rows = int(w / cell) + 2 * pad + 2, int(h / cell) + 2 * pad + 2
                body = runs(solid.buffer(slack, 4), cell, pad, cols, rows)
                if tuple(body) in seen:
                    continue
                seen.add(tuple(body))
                out.append((t, body, runs(solid.buffer(gap + slack, 4), cell, pad, cols, rows),
                            int((W - gap - w) / cell), int((H - gap - h) / cell), h))
            cache[key] = out
        return key, cache[key]

    def first_fit(occ, body, xmax, y, ylimit):
        full = ((1 << (xmax - low + 1)) - 1) << low
        while y <= ylimit:
            blocked = 0
            for r, s, n in body:
                row = occ[y + r]
                if row:
                    done = 1
                    while done < n:
                        step = min(done, n - done)
                        row |= row >> step
                        done += step
                    blocked |= row >> s
                    if blocked & full == full:
                        break
            free = full & ~blocked
            if free:
                return (free & -free).bit_length() - 1, y
            y += 1
        return None, y

    order = sorted(range(len(parts)), key=lambda i: (-parts[i].area, i))
    rows_total = int(H / cell) + 2 * pad + 4
    for count, index in enumerate(order):
        tick(count, len(order))
        key, turns = variants(parts[index])
        if not turns:
            skipped.append(index)
            continue
        for number in range(len(sheets) + 1):
            if number == len(sheets):
                sheets.append(([0] * rows_total, [], {}))
            occ, placed, resume = sheets[number]
            best = None
            for v, (t, body, halo, xmax, ymax, h) in enumerate(turns):
                if xmax < low or ymax < low:
                    continue
                limit = ymax if best is None else min(ymax, int((best[0] - h) / cell))
                x, y = first_fit(occ, body, xmax, resume.get((key, v), low), limit)
                resume[(key, v)] = y  # rows below stay blocked, because sheets only get fuller
                if x is not None and (best is None or (y * cell + h, x) < best[:2]):
                    best = (y * cell + h, x, y, t, halo)
            if best:
                _, x, y, t, halo = best
                for r, s, n in halo:
                    if y + r < rows_total:
                        occ[y + r] |= ((1 << n) - 1) << (x + s)
                placed.append((affinity.translate(t, x * cell, y * cell), index))
                break
    return [s[1] for s in sheets if s[1]], skipped
