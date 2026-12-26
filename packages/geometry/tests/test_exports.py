"""GLB, SVG und PDF: Struktur, Massstab, Maskierung, Sperre ohne Massstab."""

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from struct import unpack_from
from typing import Any

import pytest

from immo_geometry import NotCalibrated, ObjectBox, building_glb, plan_pdf, plan_svg
from immo_geometry.objects import SHAPES
from immo_model import Building
from samples import SECRET, building, flat, level, loop, node, opening, ring_walls, space, wall


def read(data: bytes) -> tuple[dict[str, Any], dict[str, list[Any]]]:
    """Liest streng: Kopf, Blöcke, Grenzen aller Zugriffe. Liefert Dreiecke je Knotenname."""
    assert data[:4] == b"glTF" and unpack_from("<II", data, 4) == (2, len(data)) and len(data) % 4 == 0
    size, kind = unpack_from("<I4s", data, 12)
    assert kind == b"JSON"
    doc = json.loads(data[20:20 + size])
    rest = 20 + size
    binary = b""
    if rest < len(data):
        length, kind = unpack_from("<I4s", data, rest)
        assert kind == b"BIN\0" and rest + 8 + length == len(data)
        binary = data[rest + 8:]
        assert 0 <= len(binary) - doc["buffers"][0]["byteLength"] < 4
    out: dict[str, list[Any]] = {}

    def values(k: int) -> list[Any]:
        a = doc["accessors"][k]
        view = doc["bufferViews"][a["bufferView"]]
        fmt, width = {("VEC3", 5126): ("<3f", 12), ("SCALAR", 5125): ("<I", 4)}[(a["type"], a["componentType"])]
        stride = view.get("byteStride", width)
        assert a["byteOffset"] + stride * (a["count"] - 1) + width <= view["byteLength"]
        assert view["byteOffset"] % 4 == 0 and view["byteOffset"] + view["byteLength"] <= len(binary)
        found = [unpack_from(fmt, binary, view["byteOffset"] + a["byteOffset"] + stride * i) for i in range(a["count"])]
        if "min" in a:
            assert a["min"] == [min(v[i] for v in found) for i in range(3)]
            assert a["max"] == [max(v[i] for v in found) for i in range(3)]
        return found

    for number in doc["scenes"][doc["scene"]].get("nodes", []):
        n = doc["nodes"][number]
        for p in doc["meshes"][n["mesh"]]["primitives"]:
            assert p["material"] < len(doc["materials"])
            points, normals = values(p["attributes"]["POSITION"]), values(p["attributes"]["NORMAL"])
            index = [i for (i,) in values(p["indices"])]
            assert len(points) == len(normals) and max(index) < len(points) and len(index) % 3 == 0
            assert all(abs(sum(x * x for x in v) - 1) < 1e-3 for v in normals)
            for i in range(0, len(index), 3):
                out.setdefault(n["name"], []).append(
                    (tuple(points[j] for j in index[i:i + 3]), p["material"], normals[index[i]]))
    return doc, out


def extent(triangles: list[Any]) -> list[tuple[float, float]]:
    return [(min(p[i] for t, _, _ in triangles for p in t), max(p[i] for t, _, _ in triangles for p in t))
            for i in range(3)]


def test_glb_is_metric_y_up_and_neutral() -> None:
    data = building_glb(flat())
    doc, groups = read(data)
    assert groups.keys() == {"walls", "floors", "ceilings", "fixed", "stairs"}
    (x0, x1), (y0, y1), (z0, z1) = extent(groups["walls"])
    assert (x0, x1, y0, y1, z0, z1) == pytest.approx((-0.15, 7.15, 0, 2.5, -5.15, 0.15), abs=1e-6)
    assert extent(groups["ceilings"])[1] == pytest.approx((2.5, 2.5))
    for word in (SECRET, "gebaeude-intern", "wohnen", "Wohnen", "mitte", "kueche", "floorplan", "Haus"):
        assert word.encode() not in data
    # Normalen zeigen nach aussen: Decken nach unten, Raumböden nach oben
    assert all(n[1] == -1 for _, _, n in groups["ceilings"])
    assert building_glb(flat()) == data


def test_glb_surfaces_and_levels() -> None:
    b = flat()
    plain, _ = read(building_glb(b))
    colours = {"wall:mitte:left": (255, 0, 0), "floor:wohnen": (0, 255, 0), "ceiling:diele": (0, 0, 255),
               "wall:fehlt:left": (1, 2, 3)}
    doc, groups = read(building_glb(b, surfaces=colours))
    found = {tuple(m["pbrMetallicRoughness"]["baseColorFactor"]): k for k, m in enumerate(doc["materials"])}
    red, green, blue = (found[tuple(float(i == k) for i in range(3)) + (1.0,)] for k in range(3))
    assert extent([t for t in groups["walls"] if t[1] == red])[0] == pytest.approx((3.9425, 3.9425))
    assert extent([t for t in groups["floors"] if t[1] == green])[0] == pytest.approx((0.15, 3.942))
    assert any(t[1] == blue for t in groups["ceilings"])
    assert len(doc["materials"]) == len(plain["materials"]) + 3  # unbekannter Schlüssel ohne Wirkung
    with pytest.raises(ValueError, match="Farbe"):
        building_glb(b, surfaces={"floor:wohnen": (0, 0, 256)})


@pytest.mark.parametrize("shape", [*SHAPES, "unbekannt"])
def test_objects_stay_inside_their_box_and_are_closed(shape: str) -> None:
    item = ObjectBox(3000, 2000, 100, 1600, 800, 900, 90, (120, 60, 30), shape)
    _, groups = read(building_glb(building(), objects=[item]))
    box = extent(groups["objects"])
    outer = ((2.6, 3.4), (0.1, 1.0), (-2.8, -1.2))
    assert all(low >= a - 1e-6 and high <= b + 1e-6 for (low, high), (a, b) in zip(box, outer))
    assert [p for pair in box for p in pair] == pytest.approx([p for pair in outer for p in pair], abs=0.09)
    for _, triangles in item.solids():
        count = Counter((p, q) for a, b, c in triangles for p, q in ((a, b), (b, c), (c, a)))
        assert all(count[(q, p)] == n for (p, q), n in count.items())


def test_object_turns_counterclockwise_and_every_normal_matches_its_triangle() -> None:
    # 2 m x 1 m um 30 Grad: die Ecke vorn rechts (+x, -y) liegt bei (1 cos + 0,5 sin, 1 sin - 0,5 cos)
    item = ObjectBox(0, 0, 0, 2000, 1000, 500, 30)
    points = {tuple(round(v) for v in p[:2]) for _, ts in item.solids() for t in ts for p in t}
    assert points == {(1116, 67), (616, 933), (-1116, -67), (-616, -933)}
    _, groups = read(building_glb(flat(20), objects=[item]))
    for triangles in groups.values():
        for (a, b, c), _, normal in triangles:
            u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
            n = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]
            size = sum(x * x for x in n) ** 0.5
            assert size > 1e-7 and [x / size for x in n] == pytest.approx(normal, abs=0.02)


def test_front_of_an_object_faces_minus_y() -> None:
    # Lehne des Stuhls liegt hinten: ohne Drehung bei +Y, um 90 Grad gegen den Uhrzeigersinn gedreht bei -X
    for turn, axis, sign in ((0, 1, 1), (90, 0, -1), (180, 1, -1), (270, 0, 1)):
        chair = ObjectBox(0, 0, 0, 500, 500, 900, turn, shape="chair")
        top = [p for _, ts in chair.solids() for t in ts for p in t if p[2] == 900]
        assert top and all(p[axis] * sign >= 199 for p in top)


@pytest.mark.parametrize("change", [{"width": 0}, {"x": float("nan")}, {"color": (0, 0, 300)}])
def test_invalid_objects(change: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        ObjectBox(**{"x": 0, "y": 0, "z": 0, "width": 1, "depth": 1, "height": 1, **change})


def test_empty_building_is_a_valid_file() -> None:
    doc, groups = read(building_glb(building(level())))
    assert groups == {} and "buffers" not in doc and "meshes" not in doc


def test_any_uncalibrated_level_blocks_the_export() -> None:
    with pytest.raises(NotCalibrated):
        building_glb(building(level("L1"), level("L2", scale="uncalibrated")))


NASTY = "</text><script>alert(1)</script>&\"'\x00\x1b\u202e\ufffe(\\"


def texts(svg: str) -> list[str]:
    return [e.text or "" for e in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}text")]


def test_svg_is_wellformed_masked_and_to_scale() -> None:
    svg = plan_svg(flat(name=NASTY), "L1", revision="rev_" + "a" * 64)
    root = ET.fromstring(svg)
    assert {e.tag.split("}")[1] for e in root.iter()} <= {"svg", "title", "rect", "text", "polygon", "polyline"}
    found = texts(svg)
    assert found[-5].startswith("</text><script>alert(1)</script>&\"'(\\") and "Wohnen <b>&\"'" in found
    assert "rev_" + "a" * 64 in found[-1] and "Unverbindlich, kein Aufmass" in found
    assert "17,82 m²" in found and "3,79 x 4,70 m" in found and {"7,30 m", "5,30 m"} <= set(found)
    assert any("1:50" in t and "kalibriert" in t for t in found)
    assert SECRET not in svg and "gebaeude-intern" not in svg and "mitte" not in svg
    # 7,30 m sind bei 1:50 auf dem Blatt 146 mm
    assert root.get("width") == f"{root.get('viewBox').split()[2]}mm"  # type: ignore[union-attr]
    walls = [e for e in root if e.get("fill") == "#222222" and e.tag.endswith("polygon")]
    xs = [float(p.split(",")[0]) for e in walls for p in (e.get("points") or "").split()]
    assert max(xs) - min(xs) == pytest.approx(146, abs=0.01)


@pytest.mark.parametrize("turn", [0, 17, 45, 60, 133])
def test_overall_size_follows_the_house_not_the_sheet(turn: int) -> None:
    found = texts(plan_svg(flat(turn), "L1"))
    sizes = sorted(float(t[:-2].replace(",", ".")) for t in found if re.fullmatch(r"\d,\d\d m", t))
    assert sizes == pytest.approx([5.3, 7.3], abs=0.011)


def test_clipped_openings_are_marked_with_their_size_from_the_model() -> None:
    items = [*ring_walls([(0, 0), (4000, 0), (4000, 3000), (0, 3000)], thickness=365), opening("t", "w0", 0, 885),
             opening("weg", "w1", 20, 150), opening("ok", "w2", 1000, 900)]
    found = texts(plan_svg(building(level("L1", *items)), "L1"))
    assert {"0,89 m*", "0,15 m*"} <= set(found) and "0,90 m*" not in found
    assert any(t.startswith("* reicht in eine Wandecke") and "Mass aus dem Modell" in t for t in found)
    found = texts(plan_svg(building(level("L1", *items, scale="uncalibrated")), "L1"))
    assert found.count("*") == 2 and not any(re.search(r"\d,\d", t) for t in found if "Revision" not in t)


def test_long_names_fit_their_room_and_missing_areas_are_said() -> None:
    walls = ring_walls([(0, 0), (1500, 0), (1500, 3000), (0, 3000)])
    long = plan_svg(building(level("L1", *walls, space("s", "Abstellraum hinter der Küche", loop(4)))), "L1")
    assert "Abstellra..." in texts(long) and "Abstellraum" not in long
    thin = ring_walls([(0, 0), (3000, 0), (3000, 250), (0, 250)], thickness=300)
    assert "Fläche nicht bestimmbar" in texts(plan_svg(building(level("L1", *thin, space("s", "R", loop(4)))), "L1"))


def objects(pdf: bytes) -> dict[int, bytes]:
    """Folgt der Querverweistabelle."""
    start = int(pdf.rsplit(b"startxref\n", 1)[1].split()[0])
    lines = pdf[start:].split(b"\n")
    assert lines[0] == b"xref"
    out = {}
    for number in range(1, int(lines[1].split()[1])):
        at = int(lines[2 + number][:10])
        assert pdf[at:].startswith(b"%d 0 obj\n" % number) and len(lines[2 + number]) == 19
        out[number] = pdf[at:pdf.index(b"endobj", at)]
    return out


def test_pdf_structure_and_text() -> None:
    pdf = plan_pdf(flat(name=NASTY), "L1", revision="rev_1")
    assert pdf.startswith(b"%PDF-1.4\n") and pdf.endswith(b"%%EOF\n")
    found = objects(pdf)
    content = found[5]
    length = int(re.search(rb"/Length (\d+)", content).group(1))  # type: ignore[union-attr]
    stream = content.split(b"stream\n", 1)[1]
    assert stream[length:].startswith(b"\nendstream")
    for text in (b"Unverbindlich, kein Aufmass", b"(Revision rev_1)", "17,82 m²".encode("cp1252"),
                 "Diele (Küche) \\ €".encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")):
        assert text in stream
    assert SECRET.encode() not in pdf and plan_pdf(flat(name=NASTY), "L1", revision="rev_1") == pdf


@pytest.mark.parametrize("turn", [0, 10])
def test_uncalibrated_plan_has_no_measures(turn: int) -> None:
    b = flat(turn, scale="uncalibrated")
    found = texts(plan_svg(b, "L1"))
    assert "Ohne Massstab: keine Masse, nicht massstäblich" in found and "Unverbindlich, kein Aufmass" in found
    assert not any(re.search(r"\d ?m|m²|\d,\d|1:", t) for t in found if not t.startswith("Revision"))
    assert "Ohne Massstab".encode() in plan_pdf(b, "L1") and "m²".encode("cp1252") not in plan_pdf(b, "L1")


@pytest.mark.parametrize("b", [
    building(level()), building(level("L1", node("a", 0, 0), node("b", 1, 0), wall("w", "a", "b"))),
    building(level("L1", *ring_walls([(-9_999_000, -9_999_000), (9_999_000, -9_999_000), (0, 9_999_000)])))])
def test_extreme_sizes(b: Building) -> None:
    ET.fromstring(plan_svg(b, "L1"))
    assert plan_pdf(b, "L1").endswith(b"%%EOF\n")
    read(building_glb(b))
