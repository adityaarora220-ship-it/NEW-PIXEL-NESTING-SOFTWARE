import csv
import ezdxf
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

def export_dxf(path, letters, ports, radius=6):
    """LEDEdit-K layout: CIRCLE = lamp, LINE = wire, single-line TEXT = port.
    Nothing else is written, so outlines or numbers cannot be misread. Saves P1 and p1 variants."""
    left = min(p.bounds[0] for p in letters) - 60
    for lower, name in ((False, path), (True, path.rsplit(".", 1)[0] + "_lowercase_port.dxf")):
        doc = ezdxf.new("R12")
        msp = doc.modelspace()
        for n, port in enumerate(ports):
            if not port.pixels:
                continue
            pts = [q[:2] for q in port.pixels]
            base = (left, pts[0][1] - 30 * n)
            msp.add_text(port.name.lower() if lower else port.name, height=10).set_placement(base)
            for a, b in zip([base] + pts, pts):
                msp.add_line(a, b)
            for point in pts:
                msp.add_circle(point, radius)
        doc.saveas(name)

def export_csv(path, s):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Item", "Value"])
        w.writerow(["Total pixels", s["total"]])
        for name, count, load in s["ports"]:
            w.writerow([f"{name} pixels", count])
            w.writerow([f"{name} load %", round(load, 1)])
        w.writerow(["Voltage", s["volts"]])
        w.writerow(["Load W", round(s["watts"], 1)])
        w.writerow(["PSU W (+20%)", round(s["psu_watts"], 1)])

def export_pdf(path, letters, ports, s):
    W, H = landscape(A3)
    c = canvas.Canvas(path, pagesize=(W, H))
    x0 = min(p.bounds[0] for p in letters); y0 = min(p.bounds[1] for p in letters)
    x1 = max(p.bounds[2] for p in letters); y1 = max(p.bounds[3] for p in letters)
    k = min((W - 60) / (x1 - x0), (H - 110) / (y1 - y0))
    T = lambda p: (30 + (p[0] - x0) * k, 30 + (p[1] - y0) * k)
    def line(points):
        for a, b in zip(points, points[1:]):
            c.line(*T(a), *T(b))
    c.setFont("Helvetica-Bold", 14)
    c.drawString(30, H - 30, "Workshop Wiring Sheet - Pixel LED Module Simulator")
    c.setFont("Helvetica", 10)
    summary = " | ".join(f"{n}: {q} px" for n, q, _ in s["ports"])
    c.drawString(30, H - 48, f"{summary} | {s['volts']} V PSU, at least {s['psu_watts']:.0f} W")
    c.drawString(30, H - 62, "Green = start (data in), black = end. Not to scale.")
    for poly in letters:
        for ring in [poly.exterior, *poly.interiors]:
            line(list(ring.coords))
    for port in ports:
        c.setStrokeColorRGB(*((0.9, 0.3, 0.3) if port.name == "P1" else (0, 0.6, 0.8)))
        for wire in port.wires:
            line(wire)
        c.setFont("Helvetica", max(2, min(7, 8 * k)))
        for n, (x, y, _) in enumerate(port.pixels, 1):
            c.circle(*T((x, y)), max(1, 6 * k))
            c.drawCentredString(*T((x, y)), str(n))
        if port.pixels:
            for pix, rgb in ((port.pixels[0], (0, 0.7, 0)), (port.pixels[-1], (0, 0, 0))):
                c.setFillColorRGB(*rgb)
                c.circle(*T(pix[:2]), max(3, 7 * k), fill=1)
            c.setFillColorRGB(0, 0, 0)
    c.save()
