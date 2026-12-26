"""Schlechte Eingaben: klare Ablehnung oder leeres Ergebnis, nie eine andere Ausnahme."""

import random
import struct
import zlib
from io import BytesIO

import numpy as np
import pytest
from PIL import Image, ImageDraw

from immo_floorplan import Analysis, PlanRejected, analyze_image, analyze_pdf
from synth import make_sample, pdf_file, style_of


def png(array: "np.ndarray[tuple[int, ...], np.dtype[np.uint8]]") -> bytes:
    out = BytesIO()
    Image.fromarray(array).save(out, "PNG")
    return out.getvalue()


def attempt(data: bytes) -> Analysis | None:
    try:
        return (analyze_pdf if data.startswith(b"%PDF-") else analyze_image)(data)
    except PlanRejected as error:
        assert str(error)
        return None


@pytest.mark.parametrize("data", [b"", b"abc", b"GIF89a" + bytes(50), b"%PDF-1.4\n%%EOF", b"%PDF-1.7" + bytes(500),
                                  b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff\xe0" + bytes(100)])
def test_garbage_is_rejected(data: bytes) -> None:
    for analyze in (analyze_image, analyze_pdf):
        with pytest.raises(PlanRejected):
            analyze(data)


def test_empty_and_dark_and_tiny() -> None:
    white = analyze_image(png(np.full((500, 700), 255, np.uint8)))
    assert white.walls == () and white.warnings == ("Keine Wände erkannt",)
    assert analyze_pdf(pdf_file(b"", 300, 300)).walls == ()
    for image in (np.zeros((500, 700), np.uint8), np.full((20, 20), 255, np.uint8)):
        with pytest.raises(PlanRejected):
            analyze_image(png(image))


def test_pixel_bomb_is_rejected_before_decoding() -> None:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", 60_000, 60_000, 8, 0, 0, 0, 0)
    with pytest.raises(PlanRejected, match="Pixel"):
        analyze_image(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", b"") + chunk(b"IEND", b""))


def test_page_limits() -> None:
    for width, height in ((20_000, 500), (3000, 100)):
        with pytest.raises(PlanRejected):
            analyze_pdf(pdf_file(b"", width, height))


def test_clutter() -> None:
    noise = np.random.default_rng(1)
    attempt(png(noise.integers(0, 256, (900, 1200), dtype=np.uint8)))
    attempt(png(np.where(noise.random((900, 1200)) < 0.2, 0, 255).astype(np.uint8)))
    for step in (6, 9, 20, 45):  # Gitter und Streifen
        image = np.full((1200, 1600), 255, np.uint8)
        image[::step] = 0
        attempt(png(image))
        image[:, ::step] = 0
        attempt(png(image))
        image = np.full((1200, 1600), 255, np.uint8)
        for k in range(0, 1600, 2 * step):
            image[:, k:k + step] = 0
        attempt(png(image))
    picture = Image.new("L", (1600, 1200), 255)
    draw, rng = ImageDraw.Draw(picture), random.Random(1)
    for _ in range(1500):
        draw.line([(rng.randrange(1600), rng.randrange(1200)) for _ in range(2)], fill=0, width=rng.randrange(1, 12))
    attempt(png(np.asarray(picture)))


def test_line_grid_is_rejected() -> None:
    image = np.full((2300, 2300), 255, np.uint8)
    for k in range(0, 2300, 28):
        image[k:k + 14, 100:2200] = 0
        for gap in range(150, 2200, 97):
            image[k:k + 14, gap:gap + 60] = 255
    with pytest.raises(PlanRejected, match="zu viele"):
        analyze_image(png(image))


@pytest.mark.parametrize("form", ["pdf", "raster"])
def test_damaged_files(form: str) -> None:
    data = make_sample(1000, style_of("voll", 1000), form).data
    rng = random.Random(3)
    for k in range(12):
        broken = bytearray(data[:rng.randrange(20, len(data))] if k % 2 else data)
        for _ in range(rng.randrange(1, 30)):
            broken[rng.randrange(8, len(broken))] = rng.randrange(256)
        attempt(bytes(broken))
