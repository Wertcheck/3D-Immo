"""Die Schranken in `surroundings` schliessen nichts aus, was die ausführliche Zählung findet."""

from math import cos, hypot, isqrt, sin
from random import Random

from hypothesis import given, strategies as st

from immo_model import Point
from immo_model.surroundings import TOL, Surroundings
from immo_model.tolerances import SURROUNDINGS_PERCENT


def counted(a: list[tuple[int, int]], b: list[tuple[int, int]], metric: bool) -> int:
    """Jede Ausrichtung, die einen Vektor aus a auf einen aus b legt; ohne Abkürzung."""
    def vectors(points: list[tuple[int, int]]) -> list[tuple[int, int, int]]:
        return sorted(((2 * x, 2 * y, isqrt(4 * x * x + 4 * y * y)) for x, y in points if x or y), key=lambda v: -v[2])

    da, db, best = vectors(a), vectors(b), 0
    for ax, ay, al in da:
        for bx, by, bl in db:
            if metric and abs(al - bl) > TOL:
                continue
            ux, uy, norm = ax * bx + ay * by, ax * by - ay * bx, al * bl if metric else al * al
            free = list(db)
            for x, y, length in da:
                px, py = (x * ux - y * uy) // norm, (x * uy + y * ux) // norm
                near = TOL if metric else length * bl // al * SURROUNDINGS_PERCENT // 100
                hit = next((q for q in free if abs(px - q[0]) <= near and abs(py - q[1]) <= near), None)
                if hit is not None:
                    free.remove(hit)
            best = max(best, len(db) - len(free))
    return best


@given(st.integers(0, 2**32), st.booleans(), st.integers(3, 8), st.integers(3, 16),
       st.sampled_from([30, 100, 400, 3000, 9000, 200_000]), st.sampled_from([0.05, 0.4, 1.0, 2.5]),
       st.sampled_from([0.0, 0.5, 0.95, 1.0, 1.05]))
def test_same_count_as_without_bounds(seed: int, metric: bool, few: int, many: int, size: int, factor: float,
                                      noise: float) -> None:
    r = Random(seed)
    a = [(r.randint(-size, size), r.randint(-size, size)) for _ in range(few)]
    turn, factor = r.uniform(0, 6.28), 1.0 if metric else factor
    b = []
    for x, y in a[:many]:  # Rauschen bis an die Toleranz und knapp darüber
        u, v = factor * (cos(turn) * x - sin(turn) * y), factor * (sin(turn) * x + cos(turn) * y)
        limit = noise * (TOL / 2 if metric else hypot(u, v) * SURROUNDINGS_PERCENT / 100)
        b.append((round(u + r.choice((-1, 1)) * limit), round(v + r.choice((-1, 1)) * limit)))
    b += [(r.randint(-size, size), r.randint(-size, size)) for _ in range(many - len(b))]
    r.shuffle(b)
    memory = Surroundings()
    one, two = (memory.star(tuple(Point(x=x, y=y) for x, y in points), (0, 0)) for points in (a, b))
    expected = counted(a, b, metric)
    for need in (r.randint(3, 8), 3, min(one.size, two.size)):  # auch aus dem Gedächtnis
        assert memory.best(one, two, metric, need) == (expected if expected >= need else 0)
