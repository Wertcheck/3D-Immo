"""Netze: geschlossen, nach aussen gerichtet, richtige Volumen und Flächen."""

from collections import Counter
from math import atan2, cos, hypot, radians, sin, tan
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from immo_geometry import NotCalibrated, UnknownElement, level_mesh, space_area_mm2, space_polygon
from immo_geometry.mesh import prism
from immo_geometry.polygon import triangulate
from immo_geometry.walls import footprints
from immo_model import Building, Point
from immo_model.geometry import cross, is_simple, strictly_inside, twice_area
from samples import building, flat, level, loop, node, opening, ring_walls, space, wall


def bodies(b: Building, level_id: str = "L1") -> dict[str, list[Any]]:
    """Dreiecke je Element; Laibungen gehören zur Wand."""
    lv = next(x for x in b.levels if x.id == level_id)
    host = {o.id: o.host_wall for o in lv.openings}
    out: dict[str, list[Any]] = {}
    for part in level_mesh(b, level_id).parts:
        out.setdefault(host.get(part.element_id, part.element_id), []).extend(part.triangles)
    return out


def normal(t: Any) -> tuple[float, float, float]:
    a, b, c = t
    u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
    return u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]


def volume(triangles: list[Any]) -> float:
    return sum(sum(n * p for n, p in zip(normal(t), t[0])) for t in triangles) / 6


def assert_closed(triangles: list[Any]) -> None:
    count = Counter((p, q) for a, b, c in triangles for p, q in ((a, b), (b, c), (c, a)))
    assert all(count[(q, p)] == n for (p, q), n in count.items())
    assert min(hypot(*normal(t)) for t in triangles) > 1e-3
    assert volume(triangles) > 0


@pytest.mark.parametrize("turn", [0, 17, 90, 211])
def test_flat_is_closed_and_has_the_right_volume(turn: int) -> None:
    b = flat(turn)
    found = bodies(b)
    walls = {w.id: found[w.id] for w in b.levels[0].walls}
    for name in (*walls, "kueche", "treppe", "platte"):
        assert_closed(found[name])
    # Ringfläche der Aussenwände plus Innenwand mal Höhe, abzüglich der Öffnungen (die Haustür endet im Eckbereich)
    ring = 7300 * 5300 - 6700 * 4700 + 115 * 4700
    holes = 300 * (1500 * 1200 + 700 * 1900 + 1200 * 2500) + 115 * 885 * 2010
    door = 300 * 2100 * (1010 - 57.5 - 1)
    assert sum(map(volume, walls.values())) == pytest.approx(ring * 2500 - holes - door, rel=2e-4)


def test_parts_face_the_right_way() -> None:
    lv = level("L1", node("a", 0, 0), node("b", 3000, 0), wall("w", "a", "b"), opening("o", "w", 1000, 900, 800, 1000),
               elevation=2800)
    parts: dict[tuple[str, str], Any] = {(p.element_id, p.part): p.triangles for p in level_mesh(building(lv), "L1").parts}
    assert parts.keys() == {("w", "wall_left"), ("w", "wall_right"), ("w", "wall_edge"), ("o", "opening")}
    for name, y in (("wall_left", 1), ("wall_right", -1)):
        assert all(normal(t)[1] * y > 0 and all(p[1] == 100 * y for p in t) for t in parts[("w", name)])
        area = sum(hypot(*normal(t)) for t in parts[("w", name)]) / 2
        assert area == pytest.approx(3000 * 2500 - 900 * 1000)
    heights = {p[2] for t in parts[("o", "opening")] for p in t}
    assert heights == {3600.0, 4600.0}


@pytest.mark.parametrize("alignment,low,high", [("center", -100, 100), ("left", 0, 200), ("right", -200, 0)])
def test_alignment(alignment: str, low: int, high: int) -> None:
    b = building(level("L1", node("a", 0, 0), node("b", 3000, 0), wall("w", "a", "b", alignment=alignment)))
    ys = [p[1] for t in bodies(b)["w"] for p in t]
    assert (min(ys), max(ys)) == (low, high)


@pytest.mark.parametrize("turn", [0, 33])
@pytest.mark.parametrize("alignment", ["center", "left", "right"])
def test_corners_have_no_gap_and_no_overlap(turn: int, alignment: str) -> None:
    c, s = cos(radians(turn)), sin(radians(turn))
    corners = [(round(c * x - s * y), round(s * x + c * y)) for x, y in ((0, 0), (5000, 0), (5000, 4000), (0, 4000))]
    items = ring_walls(corners, alignment=alignment)
    shift = {"center": 100, "left": 200, "right": 0}[alignment]
    ring = (5400 - 2 * shift) * (4400 - 2 * shift) - (5000 - 2 * shift) * (4000 - 2 * shift)
    b = building(level("L1", *items))
    assert sum(volume(t) for t in bodies(b).values()) == pytest.approx(ring * 2500, rel=1e-3)
    shared = Counter(p for f in footprints(b.levels[0]) for p in set(f.outline()))
    assert sum(n == 2 for n in shared.values()) == 12  # je Ecke innen, aussen und Mitte


angle = st.integers(0, 359)


@settings(deadline=None, max_examples=150)
@given(st.lists(st.tuples(angle, st.integers(150, 6000), st.integers(50, 500), st.sampled_from(
    ["center", "left", "right"]), st.booleans(), st.integers(0, 9), st.integers(1, 10), st.integers(0, 2400)),
    min_size=1, max_size=6))
def test_any_star_of_walls_is_closed(arms: list[Any]) -> None:
    """Beliebige Winkel, Dicken und Lagen an einem Knoten, auch übereinander und sehr kurz; dazu je eine Öffnung."""
    items: list[Any] = [node("m", 0, 0)]
    seen = {(0, 0)}
    for k, (turn, length, thickness, side, outwards, start, width, sill) in enumerate(arms):
        end = round(length * cos(radians(turn))), round(length * sin(radians(turn)))
        if end in seen:
            continue
        seen.add(end)
        names = ("m", f"e{k}") if outwards else (f"e{k}", "m")
        items += [node(f"e{k}", *end), wall(f"w{k}", *names, thickness=thickness, alignment=side)]
        real = int(hypot(*end)) - 1
        offset = real * start // 10
        items.append(opening(f"o{k}", f"w{k}", offset, max(1, min(real - offset, real * width // 10)), sill,
                             min(2500 - sill, 1200)))
    for triangles in bodies(building(level("L1", *items))).values():
        assert_closed(triangles)
        # nichts ist umgestülpt oder entartet
        assert all(cross(*((round(1000 * x), round(1000 * y)) for x, y, _ in t)) > 0
                   for t in triangles if all(p[2] == 2500 for p in t))


def bent(degrees: float, one: Any, two: Any, *openings: Any) -> Building:
    """Raum mit einem Knick in der unteren Wand; `one`, `two`: Dicke und Ausrichtung davor und danach."""
    corners = [(0, 0), (4000, 0), (8000, round(4000 * tan(radians(degrees)))), (8000, 5000), (0, 5000)]
    walls = [wall("w0", "n0", "n1", one[0], alignment=one[1]), wall("w1", "n1", "n2", two[0], alignment=two[1]),
             *(wall(f"w{k}", f"n{k}", f"n{(k + 1) % 5}", 365) for k in (2, 3, 4))]
    return building(level("L1", *(node(f"n{k}", *p) for k, p in enumerate(corners)), *walls, *openings,
                          space("s", "Raum", loop(5))))


@pytest.mark.parametrize("degrees", [-12, -5, -2, 0, 1, 3.5, 5, 6, 9, 14])
@pytest.mark.parametrize("one,two", [((365, "center"), (240, "center")), ((240, "left"), (240, "right")),
                                     ((115, "center"), (365, "left")), ((300, "center"), (300, "center"))])
def test_a_slight_bend_keeps_openings_and_fits_the_room(degrees: float, one: Any, two: Any) -> None:
    b = bent(degrees, one, two, opening("o", "w1", 100, 600), opening("p", "w0", 3000, 850))
    assert level_mesh(b, "L1").clipped_openings == ()
    assert {c.opening.id: c.end - c.start for f in footprints(b.levels[0]) for c in f.cuts} == {"o": 600, "p": 850}
    # Raumfläche und Wandkörper füllen zusammen genau das Aussenmass: keine Lücke, keine Überlappung
    walls = [f.outline() for f in footprints(b.levels[0])]
    axis = [n.position.value.xy for n in b.levels[0].nodes]
    room = space_polygon(b, "s")[0]
    for x in range(-150, 8200, 170):
        for y in range(-1500, 5200, 41):
            p = (x + 0.37, y + 0.41)
            if holds(axis, p):
                assert holds(room, p) + sum(holds(w, p) for w in walls) == 1 or near(p, [room, *walls], 2)


def holds(ring: Any, p: tuple[float, float]) -> bool:
    inside = False
    for a, b in zip(ring, (*ring[1:], ring[0])):
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
            inside = not inside
    return inside


def near(p: tuple[float, float], rings: Any, limit: float) -> bool:
    for ring in rings:
        for a, b in zip(ring, (*ring[1:], ring[0])):
            dx, dy = b[0] - a[0], b[1] - a[1]
            t = min(1, max(0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
            if hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy) < limit:
                return True
    return False


def test_openings_reaching_into_a_corner_are_reported() -> None:
    items = ring_walls([(0, 0), (4000, 0), (4000, 3000), (0, 3000)], thickness=365)
    b = building(level("L1", *items, opening("t", "w0", 0, 885), opening("weg", "w1", 20, 150),
                       opening("ok", "w2", 200, 900)))
    assert level_mesh(b, "L1").clipped_openings == ("t", "weg")
    assert not any(p.element_id == "weg" for p in level_mesh(b, "L1").parts)


@pytest.mark.parametrize("alignment", ["left", "right"])
@pytest.mark.parametrize("flip", [False, True])
def test_room_area_with_walls_beside_their_axis(alignment: str, flip: bool) -> None:
    corners = [(0, 0), (5000, 0), (5000, 4000), (0, 4000)]
    names = [(f"n{k}", f"n{(k + 1) % 4}") for k in range(4)]
    items = [*(node(f"n{k}", *p) for k, p in enumerate(corners)),
             *(wall(f"w{k}", *(p[::-1] if flip else p), 300, alignment=alignment) for k, p in enumerate(names))]
    ring = [(f"w{k}", "right" if flip else "left", *p) for k, p in enumerate(names)]
    b = building(level("L1", *items, space("s", "Raum", ring)))
    inside = (alignment == "left") != flip  # steht die ganze Wanddicke im Raum?
    assert space_area_mm2(b, "s") == ((4400 * 3400) if inside else 5000 * 4000)


def test_sharp_corner_is_capped_and_short_walls_end_square() -> None:
    far = round(4000 * tan(radians(10)))
    sharp = level("L1", node("m", 0, 0), node("a", 4000, 0), node("b", 4000, far), wall("x", "m", "a"), wall("y", "m", "b"))
    # Gehrung ungekappt: 100 / sin(5 Grad) = 1147 mm; gekappt eine Wanddicke
    assert min(p[0] for f in footprints(sharp) for p in f.outline()) == pytest.approx(-200, abs=2)
    # Innenecke jenseits der halben Wandlänge: beide enden stumpf am Knoten
    short = level("L1", node("m", 0, 0), node("a", 400, 0), node("b", 4000, 1456), wall("x", "m", "a", 200),
                  wall("y", "m", "b", 200))
    for lv in (sharp, short):
        for triangles in bodies(building(lv)).values():
            assert_closed(triangles)
    x, y = footprints(short)
    assert x.start[0][0] == pytest.approx((0, 100)) and y.start[2][0] == pytest.approx((0, -100))


@pytest.mark.parametrize("left,right", [(365, 240), (240, 365)])
def test_step_beside_a_third_wall_leaves_no_gap(left: int, right: int) -> None:
    lv = level("L1", node("m", 0, 0), node("a", -4000, 0), node("b", 4000, 0), node("c", 0, -4000),
               wall("x", "a", "m", left), wall("y", "m", "b", right), wall("z", "c", "m", 100))
    area = sum(abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(o, (*o[1:], o[0])))) / 2
               for o in (f.outline() for f in footprints(lv)))
    assert area == pytest.approx(4000 * (left + right) + 50 * (8000 - (left + right) / 2), abs=1)


def test_sharp_corner_pointing_into_the_room() -> None:
    corners = [(0, 0), (3800, 0), (4000, 3000), (4200, 0), (8000, 0), (8000, 6000), (0, 6000)]
    region = space_polygon(building(level("L1", *ring_walls(corners, thickness=240), space("s", "R", loop(7)))), "s")
    # ungekappt stünde die Spitze 1,8 m vor; gekappt eine Wanddicke
    assert max(y for x, y in region[0] if 3000 < x < 5000) == 3240


def test_parallel_faces_in_a_room() -> None:
    # 9 Grad sind keine Flucht: gleich dicke Wände haben genau eine gemeinsame Ecke
    region = space_polygon(bent(9, (300, "center"), (300, "center")), "s")
    assert len(region[0]) == 5
    assert len(space_polygon(bent(0, (365, "center"), (240, "center")), "s")[0]) == 6  # Absatz


def test_rooms_without_an_area_are_reported() -> None:
    thin = building(level("L1", *ring_walls([(0, 0), (3000, 0), (3000, 250), (0, 250)], thickness=300),
                          space("s", "Raum", loop(4))))
    assert level_mesh(thin, "L1").spaces_without_area == ("s",)
    assert level_mesh(flat(), "L1").spaces_without_area == ()


def test_openings_side_by_side_from_floor_to_ceiling() -> None:
    items = [node("a", 0, 0), node("b", 5000, 0), wall("w", "a", "b"),
             *(opening(f"o{k}", "w", 1000 * k, 1000, sill, h)
               for k, (sill, h) in enumerate(((0, 2500), (0, 2000), (500, 2000), (900, 700), (0, 900))))]
    assert_closed(bodies(building(level("L1", *items)))["w"])


L_SHAPE = [(0, 0), (6000, 0), (6000, 3000), (2500, 3000), (2500, 7000), (0, 7000)]


def test_room_area_with_a_corner_and_a_core() -> None:
    items = [*ring_walls(L_SHAPE), *ring_walls([(4000, 1000), (5000, 1000), (5000, 2000), (4000, 2000)], "k")]
    # Der Kern ist ein Loch: im Uhrzeigersinn, also an der rechten Seite seiner Wände entlang
    hole = [(f"kw{k}", "right", f"kn{(k + 1) % 4}", f"kn{k}") for k in (3, 2, 1, 0)]
    b = building(level("L1", *items, space("s", "Raum", loop(6), hole)))
    outer, inner = space_polygon(b, "s")
    assert sorted(outer) == sorted([(100, 100), (5900, 100), (5900, 2900), (2400, 2900), (2400, 6900), (100, 6900)])
    area = 5800 * 2800 + 2300 * 4000 - 1200 * 1200
    assert space_area_mm2(b, "s") == area and len(inner) == 4
    floor = next(p for p in level_mesh(b, "L1").parts if p.part == "floor")
    assert sum(normal(t)[2] for t in floor.triangles) / 2 == area
    assert all(normal(t)[2] > 0 for t in floor.triangles)
    ceiling = next(p for p in level_mesh(b, "L1").parts if p.part == "ceiling")
    assert all(normal(t)[2] < 0 and t[0][2] == 2500 for t in ceiling.triangles)


def test_room_with_different_walls_and_a_joint_in_a_straight_wall() -> None:
    corners = [(0, 0), (2000, 0), (4000, 0), (4000, 3000), (0, 3000)]
    walls = [wall("w0", "n0", "n1", 200), wall("w1", "n1", "n2", 400, alignment="left"),
             *(wall(f"w{k}", f"n{k}", f"n{(k + 1) % 5}", 300) for k in (2, 3, 4))]
    b = building(level("L1", *(node(f"n{k}", *p) for k, p in enumerate(corners)), *walls, space("s", "Raum", loop(5))))
    assert space_area_mm2(b, "s") == (2000 - 150) * (2850 - 100) + (2000 - 150) * (2850 - 400)


def test_short_wall_between_thick_ones_and_a_room_thinner_than_its_walls() -> None:
    # 100 mm Versprung zwischen 300er Wänden: der Abschnitt verschwindet aus der Innenfläche
    corners = [(0, 0), (5000, 0), (5000, 4000), (2500, 4000), (2500, 4100), (0, 4100)]
    b = building(level("L1", *ring_walls(corners, thickness=300), space("s", "Raum", loop(6))))
    region = space_polygon(b, "s")
    assert is_simple(region[0]) and 4700 * 3700 < space_area_mm2(b, "s") < 4700 * 3800
    for triangles in bodies(b).values():
        assert_closed(triangles) if triangles[0][0][2] == 0 and len(triangles) > 8 else None
    thin = building(level("L1", *ring_walls([(0, 0), (3000, 0), (3000, 250), (0, 250)], thickness=300),
                          space("s", "Raum", loop(4))))
    assert space_polygon(thin, "s") == () and space_area_mm2(thin, "s") == 0
    assert not [p for p in level_mesh(thin, "L1").parts if p.part == "floor"]


@settings(deadline=None, max_examples=200)
@given(st.lists(st.tuples(st.integers(0, 60), st.integers(0, 60)), min_size=3, max_size=14, unique=True),
       st.booleans())
def test_triangulation_keeps_area_and_uses_every_corner(points: list[tuple[int, int]], with_hole: bool) -> None:
    middle = (sum(p[0] for p in points) // len(points), sum(p[1] for p in points) // len(points))
    ring = sorted((p for p in points if p != middle), key=lambda p: (atan2(p[1] - middle[1], p[0] - middle[0]), p))
    if not is_simple(ring):
        return
    region = [[(100 * x, 100 * y) for x, y in ring]]
    if with_hole:
        x, y = 100 * middle[0], 100 * middle[1]
        hole = [(x, y), (x, y + 7), (x + 7, y + 7), (x + 7, y)]
        if all(strictly_inside(p, region[0]) for p in hole) and all(
                abs(cross(a, b, (x, y))) > 20 * hypot(b[0] - a[0], b[1] - a[1])
                for a, b in zip(region[0], region[0][1:] + region[0][:1])):
            region.append(hole)
    faces = triangulate(region)
    assert all(cross(*t) > 0 for t in faces)
    assert sum(cross(*t) for t in faces) == abs(twice_area(region[0])) - sum(abs(twice_area(h)) for h in region[1:])
    assert {p for t in faces for p in t} == {p for r in region for p in r}
    if len(region) == 1:
        assert_closed(list(prism([Point(x=x, y=y) for x, y in region[0]], 0, 50)))


def test_hole_whose_bridge_runs_along_an_edge_line() -> None:
    # Ecke des Lochs auf der Verlängerung einer Aussenkante, einspringende Ecke dazwischen
    region = [[(0, 0), (900, 0), (900, 300), (600, 300), (600, 600), (900, 600), (900, 900), (0, 900)],
              [(200, 300), (200, 600), (500, 600), (500, 300)]]
    for turned in (region, [[(-y, x) for x, y in r] for r in region], [[(-x, -y) for x, y in r] for r in region]):
        faces = triangulate(turned)
        assert sum(cross(*t) for t in faces) == 2 * (900 * 900 - 300 * 300 - 300 * 300)
        assert all(cross(*t) > 0 for t in faces)


def test_many_holes() -> None:
    region = [[(0, 0), (10_000, 0), (10_000, 10_000), (0, 10_000)]]
    region += [[(x, y), (x, y + 900), (x + 900, y + 900), (x + 900, y)]
               for x in range(1000, 9000, 2000) for y in range(1000, 9000, 2000)][:15]
    faces = triangulate(region)
    assert sum(cross(*t) for t in faces) == 2 * (10_000**2 - 15 * 900**2) and all(cross(*t) > 0 for t in faces)


def test_unknown_and_uncalibrated() -> None:
    b = flat(scale="uncalibrated")
    with pytest.raises(UnknownElement):
        level_mesh(b, "fehlt")
    with pytest.raises(UnknownElement):
        space_polygon(b, "fehlt")
    with pytest.raises(NotCalibrated):
        space_area_mm2(b, "wohnen")
