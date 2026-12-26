"""Dateien lesen: PDF-Seite oder Bild als Graustufen, Massstabsangabe als Hinweis."""

from __future__ import annotations

import codecs
import re
from io import BytesIO
from typing import Literal

import numpy as np
import pypdfium2  # type: ignore[import-untyped]
from PIL import Image, ImageOps, JpegImagePlugin, PngImagePlugin  # noqa: F401 - vor einer Sandbox-Sperre laden

from .analysis import VERSION, Analysis, Opening, PlanRejected, Room, ScaleHint, Vertex, Wall
from .graph import Graph, build
from .strips import Gray, find_segments

MAX_BYTES = 50_000_000
MAX_PIXELS = 50_000_000
MAX_SIDE = 20_000
MIN_SIDE = 200
MAX_PAGE_PT = 14_400
MAX_PAGES = 50
MAX_OBJECTS = 100_000
#: Längste Seite des ausgewerteten Bilds
WORK_SIDE = 2400

codecs.lookup("utf-16-le")  # braucht pypdfium2 für Text; später liesse eine Sandbox das Nachladen nicht zu

_RATIO = re.compile(r"(?<![\d.,:])1\s?:\s?(\d{2,4})(?![\d:]|[.,]\d)")
_USUAL_RATIOS = {10, 20, 25, 50, 75, 100, 125, 150, 200, 250, 500, 1000}


def analyze_image(data: bytes) -> Analysis:
    if len(data) > MAX_BYTES:
        raise PlanRejected("Datei ist zu gross")
    if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        raise PlanRejected("Nur PNG und JPEG werden ausgewertet")
    try:
        image = Image.open(BytesIO(data), formats=["PNG", "JPEG"])
        if image.width * image.height > MAX_PIXELS or max(image.size) > MAX_SIDE:
            raise PlanRejected("Bild hat zu viele Pixel")
        if image.format == "JPEG":
            orientation = image.getexif().get(0x0112, 1)
            turned = orientation in (5, 6, 7, 8)
        else:
            turned = False
        width, height = image.size[::-1] if turned else image.size
        if min(width, height) < MIN_SIDE:
            raise PlanRejected("Bild ist zu klein für eine Auswertung")
        if image.format == "JPEG":
            image.draft("L", (WORK_SIDE, WORK_SIDE))
        gray = _flat(image)
        if image.format == "JPEG":
            gray = _upright(gray, orientation)
    except PlanRejected:
        raise
    except MemoryError as error:
        raise PlanRejected("Bild ist zu aufwendig") from error
    except Image.DecompressionBombError as error:
        raise PlanRejected("Bild hat zu viele Pixel") from error
    except (OSError, ValueError, SyntaxError, TypeError, KeyError, IndexError, OverflowError) as error:
        raise PlanRejected("Bild ist defekt oder nicht unterstützt") from error
    return _analyze(gray, False, "px", width, height, (), ())


def _flat(image: Image.Image) -> Image.Image:
    """Verkleinerte Graustufen auf weissem Grund; erst verkleinern, damit grosse Bilder in den Speicher passen."""
    small = (WORK_SIDE, WORK_SIDE)
    if image.mode.startswith(("I", "F")):  # 16 Bit
        gray = image.convert("I").point(lambda v: v * (1 / 256)).convert("L")
    elif "A" in image.getbands() or "transparency" in image.info:
        layer = image.convert("RGBA")
        layer.thumbnail(small, reducing_gap=2.0)
        return Image.alpha_composite(Image.new("RGBA", layer.size, "white"), layer).convert("L")
    else:
        gray = image.convert("L")
    gray.thumbnail(small, reducing_gap=2.0)
    return gray


def _upright(image: Image.Image, orientation: object) -> Image.Image:
    turn = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM,
            5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
            8: Image.Transpose.ROTATE_90}.get(orientation if isinstance(orientation, int) else 1)
    return image if turn is None else image.transpose(turn)


def analyze_pdf(data: bytes) -> Analysis:
    """Wertet die erste Seite aus."""
    if len(data) > MAX_BYTES:
        raise PlanRejected("Datei ist zu gross")
    if not data.startswith(b"%PDF-"):
        raise PlanRejected("Keine PDF-Datei")
    warnings: list[str] = []
    try:
        document = pypdfium2.PdfDocument(data)
        try:
            pages = len(document)
            if not 1 <= pages <= MAX_PAGES:
                raise PlanRejected("Seitenzahl nicht zulässig")
            if pages > 1:
                warnings.append("Nur die erste Seite wurde ausgewertet")
            page = document[0]
            width, height = page.get_size()
            if not (1 <= min(width, height) and max(width, height) <= MAX_PAGE_PT):
                raise PlanRejected("Seitengrösse nicht zulässig")
            if pypdfium2.raw.FPDFPage_CountObjects(page) > MAX_OBJECTS:
                raise PlanRejected("Seite hat zu viele Objekte")
            hints = _scale_hints(page)
            paths = images = 0
            for item in list(page.get_objects(max_depth=1)):
                if item.type == pypdfium2.raw.FPDF_PAGEOBJ_TEXT:
                    page.remove_obj(item)  # Schrift stört nur; Inhalte werden nicht gedeutet
                paths += item.type in (pypdfium2.raw.FPDF_PAGEOBJ_PATH, pypdfium2.raw.FPDF_PAGEOBJ_FORM)
                images += item.type == pypdfium2.raw.FPDF_PAGEOBJ_IMAGE
            if images and paths < 20:
                warnings.append("PDF enthält ein Bild statt Vektoren; Ergebnis wie bei einem Rasterplan")
            gray = page.render(scale=WORK_SIDE / max(width, height), grayscale=True, may_draw_forms=False).to_pil().convert("L")
        finally:
            document.close()
    except PlanRejected:
        raise
    except MemoryError as error:
        raise PlanRejected("PDF ist zu aufwendig") from error
    except (pypdfium2.PdfiumError, OSError, ValueError, TypeError) as error:
        raise PlanRejected("PDF ist defekt, verschlüsselt oder nicht unterstützt") from error
    if min(gray.size) < MIN_SIDE:
        raise PlanRejected("Seite ist zu schmal für eine Auswertung")
    return _analyze(gray, not images, "pt", width, height, hints, tuple(warnings))


def _scale_hints(page: pypdfium2.PdfPage) -> tuple[ScaleHint, ...]:
    text = page.get_textpage()
    if text.count_chars() > 200_000:
        return ()
    found = {int(m) for m in _RATIO.findall(text.get_text_bounded())} & _USUAL_RATIOS
    return tuple(ScaleHint(ratio=n, mm_per_unit=n * 25.4 / 72) for n in sorted(found)[:8])


def _analyze(image: Image.Image, sharp: bool, unit: Literal["px", "pt"], width: float, height: float,
             hints: tuple[ScaleHint, ...], warnings: tuple[str, ...]) -> Analysis:
    gray: Gray = np.asarray(image, dtype=np.uint8)
    try:
        segments, rotation, matrix = find_segments(gray, sharp)
        graph = build(segments)
    except MemoryError as error:
        raise PlanRejected("Plan ist zu aufwendig") from error
    factor = width / image.width
    a, b, c, d, e, f = matrix
    vertices = tuple(Vertex(x=round((a * x + b * y + c) * factor, 3), y=round((d * x + e * y + f) * factor, 3))
                     for x, y in graph.vertices)
    return Analysis(
        version=VERSION, unit=unit, width=width, height=height, rotation_deg=rotation, vertices=vertices,
        walls=tuple(Wall(start=w.start, end=w.end, thickness=round(w.thickness * factor, 3), exterior=w.exterior,
                         confidence=round(w.confidence, 2)) for w in graph.walls),
        openings=tuple(Opening(wall=o.wall, kind=o.kind, offset=round(o.offset * factor, 3),
                               width=round(o.width * factor, 3), confidence=round(o.confidence, 2))
                       for o in graph.openings),
        rooms=tuple(Room(rings=r, confidence=round(_room_confidence(graph, r), 2)) for r in graph.rooms),
        scale_hints=hints, warnings=(*warnings, *_doubts(graph)))


def _room_confidence(graph: Graph, rings: tuple[tuple[int, ...], ...]) -> float:
    known = {frozenset((w.start, w.end)): w.confidence for w in graph.walls}
    return min(known[frozenset((ring[k - 1], v))] for ring in rings for k, v in enumerate(ring))


def _doubts(graph: Graph) -> tuple[str, ...]:
    if not graph.walls:
        return ("Keine Wände erkannt",)
    out = []
    if not graph.rooms:
        out.append("Kein geschlossener Raum erkannt")
    if not any(o.kind == "door" for o in graph.openings):
        out.append("Keine Tür mit Aufschlag erkannt")
    return tuple(out)
