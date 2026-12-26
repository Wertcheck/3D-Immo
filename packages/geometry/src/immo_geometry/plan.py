"""Grundriss einer Etage als SVG und PDF. Beide zeichnen dasselbe Blatt in Papier-mm, Ursprung oben links."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, pi, radians, sin
from typing import Literal

from immo_model import Building, FixedElement, Level, Opening, Stair
from immo_model.geometry import XY, Region, edges, twice_area
from immo_model.invariants import Index, space_rings, wall_nodes
from immo_model.serialization import model_hash

from .common import XYf, get_level, is_calibrated
from .polygon import triangulate
from .spaces import inner_region, region_area2
from .walls import Footprint, footprints

SHEETS = ((210, 297), (297, 210), (297, 420), (420, 297))
SCALES = (50, 100, 200, 500, 1000, 2000, 5000, 10_000, 20_000, 50_000, 100_000, 200_000)
SIDE, TOP, BOTTOM = 22, 28, 34
NOTICE = "unverbindlich, kein Aufmass"
NO_SCALE = "Ohne Massstab: keine Masse, nicht massstäblich"
INK, GREY, LIGHT, PAPER = (34, 34, 34), (120, 120, 120), (232, 232, 232), (255, 255, 255)

Color = tuple[int, int, int]


@dataclass(frozen=True)
class Shape:
    points: tuple[XYf, ...]
    fill: Color | None = None
    stroke: Color | None = None
    width: float = 0.2
    closed: bool = True


@dataclass(frozen=True)
class Label:
    x: float
    y: float
    text: str
    size: float = 2.5
    anchor: Literal["start", "middle"] = "start"
    turn: float = 0.0
    """Grad gegen den Uhrzeigersinn."""


@dataclass(frozen=True)
class Sheet:
    width: int
    height: int
    items: tuple[Shape | Label, ...]


def _clean(text: str, limit: int) -> str:
    """Ohne Steuer- und Richtungszeichen, gekürzt. Maskiert wird beim Schreiben."""
    text = "".join(" " if c.isspace() else c for c in text if c.isspace() or unicodedata.category(c)[0] != "C")
    return text if len(text) <= limit else text[:max(limit - 3, 1)] + "..."


def _number(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _metres(mm: float) -> str:
    return f"{_number(round(mm) / 1000)} m"


class _Drawing:
    def __init__(self, points: list[XYf], to_scale: bool) -> None:
        points = points or [(0.0, 0.0), (1000.0, 1000.0)]
        self.x0, self.x1 = min(p[0] for p in points), max(p[0] for p in points)
        self.y0, self.y1 = min(p[1] for p in points), max(p[1] for p in points)
        w, h = max(self.x1 - self.x0, 1.0), max(self.y1 - self.y0, 1.0)

        def fits(sheet: tuple[int, int], scale: float) -> bool:
            return w / scale <= sheet[0] - 2 * SIDE and h / scale <= sheet[1] - TOP - BOTTOM

        if to_scale:
            self.scale, (self.width, self.height) = next(
                (float(s), sheet) for s in SCALES for sheet in SHEETS if fits(sheet, s))
        else:
            self.width, self.height = SHEETS[1] if w > h else SHEETS[0]
            self.scale = max(w / (self.width - 2 * SIDE), h / (self.height - TOP - BOTTOM))
        self.left = (self.width - w / self.scale) / 2
        self.base = TOP + (self.height - TOP - BOTTOM + h / self.scale) / 2
        self.items: list[Shape | Label] = []

    def at(self, p: XYf) -> XYf:
        return self.left + (p[0] - self.x0) / self.scale, self.base - (p[1] - self.y0) / self.scale

    def shape(self, points: Iterable[XYf], fill: Color | None = None, stroke: Color | None = None,
              width: float = 0.2, closed: bool = True) -> None:
        self.items.append(Shape(tuple(self.at(p) for p in points), fill, stroke, width, closed))

    def dimension(self, start: XYf, end: XYf, away: XYf, text: str) -> None:
        """Masslinie mit Endstrichen, 7 mm neben der Strecke in Richtung `away`; Text in Leserichtung darüber."""
        dx, dy = away[0], -away[1]  # Papier: y nach unten
        a, b = ((p[0] + 7 * dx, p[1] + 7 * dy) for p in (self.at(start), self.at(end)))
        for p, q in ((a, b), *(((e[0] - 1.5 * dx, e[1] - 1.5 * dy), (e[0] + 1.5 * dx, e[1] + 1.5 * dy))
                               for e in (a, b))):
            self.items.append(Shape((p, q), stroke=GREY, width=0.15, closed=False))
        angle = atan2(a[1] - b[1], b[0] - a[0])
        if abs(angle) > pi / 2 + 0.02:  # sonst stünde der Text auf dem Kopf
            angle -= pi if angle > 0 else -pi
        self.items.append(Label((a[0] + b[0]) / 2 - sin(angle), (a[1] + b[1]) / 2 - cos(angle), text, 2.5, "middle",
                                degrees(angle)))


def _opening(d: _Drawing, f: Footprint, o: Opening, start: float, end: float) -> None:
    def quad(a: float, b: float, low: float, high: float) -> list[XYf]:
        return [f.world(p) for p in ((a, low), (b, low), (b, high), (a, high))]

    d.shape(quad(start, end, f.low, f.high), PAPER, PAPER, 0.1)
    if o.kind.value == "window":
        middle = (f.low + f.high) / 2
        d.shape(quad(start, end, f.low, f.high), None, INK, 0.15)
        d.shape([f.world((start, middle)), f.world((end, middle))], None, INK, 0.15, False)
    elif o.kind.value == "door" and o.hinge is not None:
        at_start, to_left = o.hinge.value.startswith("start"), o.hinge.value.endswith("left")
        s, along = (start, 1) if at_start else (end, -1)
        t, across = (f.high, 1) if to_left else (f.low, -1)
        leaf = end - start
        arc = [(s + along * leaf * sin(k * pi / 24), t + across * leaf * cos(k * pi / 24)) for k in range(13)]
        d.shape([f.world(p) for p in ((s, t), *arc)], None, GREY, 0.15, False)


def _clipped(d: _Drawing, f: Footprint, o: Opening, calibrated: bool) -> None:
    """Kennzeichnet eine nicht massstäblich gezeichnete Öffnung mit ihrem Mass aus dem Modell."""
    length = min(p[0] for p in (*f.end[0], *f.end[2]))
    edge = min(8 * d.scale, length / 2)  # Text neben der Wand, nicht auf der Nachbarwand
    s = min(max(o.offset.value + o.width.value / 2, edge), length - edge)
    x, y = d.at(f.world((s, f.high + 5 * d.scale)))
    d.items.append(Label(x, y + 0.8, (_metres(o.width.value) if calibrated else "") + "*", 2.3, "middle"))


def _room_label(d: _Drawing, name: str, region: Region, axis: Region, calibrated: bool) -> None:
    ring = region or axis
    x0, y0 = (sum(p[i] for p in max(triangulate(ring), key=twice_area)) / 3 for i in (0, 1))
    x, y = d.at((x0, y0))
    # waagrechter Platz um den Mittelpunkt; mittlere Zeichenbreite rund die halbe Schrifthöhe
    cuts = [a[0] + (y0 - a[1]) * (b[0] - a[0]) / (b[1] - a[1]) - x0
            for r in ring for a, b in edges(r) if (a[1] > y0) != (b[1] > y0)]
    room = 2 * min(map(abs, cuts)) / d.scale
    lines = [_clean(name, min(40, max(4, int(room / 1.4))))]
    if calibrated:
        lines.append(f"{_number(region_area2(region) / 2e6)} m²" if region else "Fläche nicht bestimmbar")
        outer: list[XY] = list(region[0]) if len(region) == 1 else []
        if len(outer) == 4 and all(a[0] == b[0] or a[1] == b[1] for a, b in edges(outer)):
            w, h = (max(p[i] for p in outer) - min(p[i] for p in outer) for i in (0, 1))
            lines.append(f"{_number(w / 1000)} x {_metres(h)}")
    for k, text in enumerate(lines):
        d.items.append(Label(x, y + 3.2 * k, text, 2.8 if k == 0 else 2.3, "middle"))


def _main_direction(walls: list[Footprint]) -> float:
    """Richtung der meisten Wandlänge in Grad, -45 bis 45; genau die der längsten Wand dieser Richtung."""
    found: dict[int, list[tuple[float, float]]] = {}
    for f in walls:
        (a, b) = (f.world((max(p[0] for p in end[0]), 0)) for end in (f.start, f.end))
        length, turn = hypot(b[0] - a[0], b[1] - a[1]), degrees(atan2(f.uy, f.ux)) % 90
        found.setdefault(round(turn) % 90, []).append((length, turn))
    if not found:
        return 0.0
    _, turn = max(max(found.values(), key=lambda v: sum(x[0] for x in v)))
    return turn - 90 if turn > 45 else turn


def _level_name(index: int) -> str:
    """Wie in der Web-App (`labels.ts`)."""
    if index == 0:
        return "Erdgeschoss"
    number = "" if index == -1 else f"{abs(index)}. "
    return f"{number}{'Obergeschoss' if index > 0 else 'Untergeschoss'}"


def _sheet(building: Building, level: Level, revision: str | None) -> Sheet:
    calibrated = is_calibrated(level)
    walls = footprints(level)
    outlines = [f.outline() for f in walls]
    outlined: list[Stair | FixedElement] = [*level.stairs, *level.fixed_elements]
    areas = [[(float(p.x), float(p.y)) for p in e.outline.value] for e in outlined]
    corners = [p for ring in (*outlines, *areas) for p in ring]
    # Gesamtmasse entlang der Hauptrichtung des Hauses, nicht des Blatts
    turn = _main_direction(walls)
    c, s = cos(radians(turn)), sin(radians(turn))
    us, vs = [c * x + s * y for x, y in corners] or [0.0], [c * y - s * x for x, y in corners] or [0.0]

    def world(u: float, v: float) -> XYf:
        return c * u - s * v, s * u + c * v

    frame = [world(u, v) for u, v in ((min(us), min(vs)), (max(us), min(vs)), (min(us), max(vs)), (max(us), max(vs)))]
    d = _Drawing([*corners, *(frame if corners else [])], calibrated)
    for ring in areas:
        d.shape(ring, LIGHT, GREY)
    for ring in outlines:
        d.shape(ring, INK, INK, 0.05)
    for f in walls:
        for cut in f.cuts:
            _opening(d, f, cut.opening, cut.start, cut.end)
    for f in walls:
        for o in f.clipped:
            _clipped(d, f, o, calibrated)
    index, shared = Index(level), wall_nodes(level)
    for space in level.spaces:
        axis = space_rings(index, space, shared)
        assert not isinstance(axis, str)  # Invariante 3
        _room_label(d, space.name.value, inner_region(level, space), axis, calibrated)
    if calibrated and corners:
        d.dimension(frame[0], frame[1], (s, -c), _metres(max(us) - min(us)))
        d.dimension(frame[0], frame[2], (-c, -s), _metres(max(vs) - min(vs)))
    status = f"Massstab 1:{d.scale:.0f} ({d.width} x {d.height} mm), kalibriert" if calibrated else NO_SCALE
    foot = d.height - 16
    if any(f.clipped for f in walls):
        d.items.append(Label(SIDE, foot - 4, "* reicht in eine Wandecke und ist verkürzt oder nicht gezeichnet"
                             + ("; Mass aus dem Modell" if calibrated else ""), 2.3))
    d.items += [
        Label(SIDE, 14, _clean(building.name, 70), 4.5),
        Label(SIDE, 20, f"Grundriss, {_level_name(level.index.value)}", 3),
        Label(SIDE, foot, status, 2.8),
        Label(SIDE, foot + 4, NOTICE[0].upper() + NOTICE[1:], 2.8),
        Label(SIDE, foot + 8, f"Revision {_clean(revision or model_hash(building), 80)}", 2.2)]
    return Sheet(d.width, d.height, tuple(d.items))


def _f(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".").replace("-0", "0", value > -0.0005)


def _xml(text: str) -> str:
    for a, b in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&quot;"), ("'", "&#39;")):
        text = text.replace(a, b)
    return text


def plan_svg(building: Building, level_id: str, *, revision: str | None = None) -> str:
    """Grundriss als eigenständiges SVG ohne Skripte, Verweise und Element-IDs; auf dem Blatt massstäblich.

    `revision` ist die Kennung der Revision; ohne Angabe steht der Hash des Modells. Ohne Massstab keine Masse.
    """
    sheet = _sheet(building, get_level(building, level_id), revision)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{sheet.width}mm" height="{sheet.height}mm" '
           f'viewBox="0 0 {sheet.width} {sheet.height}" font-family="Helvetica, Arial, sans-serif">',
           f"<title>Grundriss, {NOTICE}</title>", f'<rect width="{sheet.width}" height="{sheet.height}" fill="#fff"/>']
    for item in sheet.items:
        if isinstance(item, Label):
            place = f'x="{_f(item.x)}" y="{_f(item.y)}"'
            if item.turn:
                place += f' transform="rotate({_f(-item.turn)} {_f(item.x)} {_f(item.y)})"'
            anchor = ' text-anchor="middle"' if item.anchor == "middle" else ""
            out.append(f'<text {place} font-size="{_f(item.size)}"{anchor} fill="#222">{_xml(item.text)}</text>')
            continue
        points = " ".join(f"{_f(x)},{_f(y)}" for x, y in item.points)
        fill = "none" if item.fill is None else "#%02x%02x%02x" % item.fill
        stroke = "" if item.stroke is None else ' stroke="#%02x%02x%02x" stroke-width="%s"' % (
            *item.stroke, _f(item.width))
        out.append(f'<{"polygon" if item.closed else "polyline"} points="{points}" fill="{fill}"{stroke}/>')
    return "\n".join([*out, "</svg>", ""])


#: Punkt je mm
PT = 72 / 25.4


def _pdf_text(text: str) -> bytes:
    """Zeichen ausserhalb von Windows-1252 werden zu `?`."""
    raw = text.encode("cp1252", "replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _pdf_content(sheet: Sheet) -> bytes:
    def xy(p: XYf) -> str:
        return f"{_f(p[0] * PT)} {_f((sheet.height - p[1]) * PT)}"

    def rgb(color: Color, operator: str) -> str:
        return " ".join(_f(v / 255) for v in color) + f" {operator}"

    out: list[bytes] = [b"1 j 1 J"]
    for item in sheet.items:
        if isinstance(item, Label):
            size = item.size * PT
            # mittlere Zeichenbreite von Helvetica; genügt zum Zentrieren
            back = len(item.text) * item.size * 0.25 if item.anchor == "middle" else 0.0
            c, s = cos(radians(item.turn)), sin(radians(item.turn))
            p = item.x - back * c, item.y + back * s
            out.append(f"BT {rgb(INK, 'rg')} /F1 {_f(size)} Tf {_f(c)} {_f(s)} {_f(-s)} {_f(c)} {xy(p)} Tm (".encode() + _pdf_text(item.text)
                       + b") Tj ET")
            continue
        path = " ".join(f"{xy(p)} {'l' if k else 'm'}" for k, p in enumerate(item.points))
        parts = []
        if item.fill is not None:
            parts.append(rgb(item.fill, "rg"))
        if item.stroke is not None:
            parts.append(f"{rgb(item.stroke, 'RG')} {_f(item.width * PT)} w")
        paint = {(True, True): "B", (True, False): "f", (False, True): "S", (False, False): "n"}[
            (item.fill is not None, item.stroke is not None)]
        out.append(" ".join([*parts, path, *(["h"] if item.closed else []), paint]).encode())
    return b"\n".join(out)


def plan_pdf(building: Building, level_id: str, *, revision: str | None = None) -> bytes:
    """Dasselbe Blatt wie `plan_svg` als einseitiges PDF; bei Ausdruck in Originalgrösse massstäblich."""
    sheet = _sheet(building, get_level(building, level_id), revision)
    content = _pdf_content(sheet)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_f(sheet.width * PT)} {_f(sheet.height * PT)}] "
         "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>").encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
    return bytes(out)
