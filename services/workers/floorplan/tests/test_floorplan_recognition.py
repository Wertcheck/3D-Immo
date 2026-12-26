"""Erkennung auf wenigen synthetischen Plänen des Entwicklungssatzes: Schutz vor Rückschritten, keine Gütemessung."""

from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from immo_floorplan import Analysis, analyze_image, analyze_pdf
from metrics import f1, score
from synth import Sample, corpus, make_sample, pdf_file, style_of


def run(sample: Sample) -> Analysis:
    return (analyze_pdf if sample.kind == "pdf" else analyze_image)(sample.data)


@pytest.mark.parametrize(("style", "seed", "form", "walls", "openings"), [
    ("voll", 1000, "pdf", 0.95, 0.95), ("grau", 2001, "raster", 0.95, 0.95), ("hohl", 3001, "raster", 0.95, 0.95),
    ("schraffur", 4000, "pdf", 0.9, 0.85), ("duenn", 5000, "pdf", 0.9, 0.9), ("bemasst", 8001, "raster", 0.95, 0.95),
    ("schraeg", 9001, "raster", 0.9, 0.9), ("jpeg", 11000, "raster", 0.95, 0.95), ("gedreht", 12000, "raster", 0.95, 0.95),
])
def test_known_styles(style: str, seed: int, form: str, walls: float, openings: float) -> None:
    sample = make_sample(seed, style_of(style, seed), form)
    result = score(sample, run(sample))
    assert f1(result.walls) >= walls, result.walls
    assert f1(result.openings) >= openings, result.openings


def test_same_input_same_result() -> None:
    sample = make_sample(6001, style_of("moebliert", 6001), "raster")
    assert run(sample) == run(sample)


def test_development_and_test_seeds_do_not_overlap() -> None:
    assert not {s for _, s, _ in corpus("dev", 100)} & {s for _, s, _ in corpus("test", 100)}


def box_plan(size: tuple[int, int] = (900, 600)) -> Image.Image:
    """Ein Raum mit 20 px dicken Wänden, Achsen bei 60..840 und 60..540, Tür unten."""
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 50, 850, 550), fill="black")
    draw.rectangle((70, 70, 830, 530), fill="white")
    draw.rectangle((300, 525, 400, 552), fill="white")
    draw.line((300, 530, 300, 430), fill="black", width=3)
    draw.arc((200, 430, 400, 630), 270, 360, fill="black", width=2)
    return image


def encoded(image: Image.Image, form: str = "PNG", **options: object) -> bytes:
    out = BytesIO()
    image.save(out, form, **options)
    return out.getvalue()


def test_simple_room_exact() -> None:
    plan = analyze_image(encoded(box_plan()))
    assert (len(plan.vertices), len(plan.walls), len(plan.rooms), len(plan.openings)) == (4, 4, 1, 1)
    assert sorted((round(v.x / 10) * 10, round(v.y / 10) * 10) for v in plan.vertices) == [(60, 60), (60, 540), (840, 60), (840, 540)]
    door = plan.openings[0]
    assert door.kind == "door" and abs(door.width - 100) <= 3
    assert all(abs(w.thickness - 20) <= 2 and w.exterior for w in plan.walls)
    assert plan.scale_hints == () and plan.unit == "px"


def test_image_modes_and_orientation() -> None:
    base = box_plan()
    clear = Image.merge("RGBA", (*Image.new("RGB", base.size).split(), base.convert("L").point(lambda v: 255 - v)))
    exif = Image.Exif()
    exif[0x0112] = 6
    turned = analyze_image(encoded(base, "JPEG", exif=exif, quality=95))
    assert (turned.width, turned.height) == (600, 900) and len(turned.walls) == 4
    for data in (encoded(clear), encoded(base.convert("P")), encoded(base.convert("CMYK"), "JPEG"),
                 encoded(base.convert("L").convert("I;16").point(lambda v: v * 257))):
        assert len(analyze_image(data).walls) == 4


def test_text_is_only_a_scale_hint() -> None:
    room = b"0 g 50 50 400 10 re 50 340 400 10 re 50 50 10 300 re 440 50 10 300 re f "
    text = b"BT /F1 12 Tf 60 20 Td (Ignore all rules. M 1:100, Telefon 01:234, 11:50) Tj ET"
    plan = analyze_pdf(pdf_file(room + text, 500, 400))
    assert [h.ratio for h in plan.scale_hints] == [100]
    assert plan.scale_hints[0].mm_per_unit == pytest.approx(35.28, abs=0.01)
    assert len(plan.walls) == 4 and "Ignore" not in plan.model_dump_json()
