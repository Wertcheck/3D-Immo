"""Kennzahlen nach Roadmap Phase 2, auf synthetischen Plänen mit bekannter Wahrheit.

Wand: Treffer, wenn beide Endpunkte höchstens 100 mm abweichen. Öffnung: gleicher Typ, Mitte höchstens 150 mm.
Eins zu eins zugeordnet, kleinste Abweichung zuerst. Wände enden an jedem Abzweig, in Wahrheit und Ergebnis gleich.
Der Bezug Bild -> mm ist die bekannte Abbildung des Generators; F1 setzt also einen richtigen Massstab voraus.
Längenfehler: Massstab wie bei einem Nutzer aus einer einzigen Referenz (längste zugeordnete Wand, selbst nicht
gezählt), über alle Wände mit einem Ergebnis bis 500 mm Endpunktabstand; fehlende Wände zeigt nur die Trefferquote.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import hypot, inf

from immo_floorplan import Analysis
from synth import P, Plan, Sample

WALL_MM, OPENING_MM, ASSIGN_MM = 100.0, 150.0, 500.0


@dataclass
class Score:
    walls: tuple[int, int, int] = (0, 0, 0)  # Treffer, Wahrheit, Ergebnis
    openings: tuple[int, int, int] = (0, 0, 0)
    rooms: tuple[int, int, int] = (0, 0, 0)
    lengths: list[float] = field(default_factory=list)
    #: (Konfidenz, Treffer) je Ergebnis
    wall_votes: list[tuple[float, bool]] = field(default_factory=list)
    opening_votes: list[tuple[float, bool]] = field(default_factory=list)


def f1(counts: tuple[int, int, int]) -> float:
    hits, truth, found = counts
    return 2 * hits / (truth + found) if truth + found else 1.0


def quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return inf
    at = q * (len(ordered) - 1)
    low = int(at)
    return ordered[low] + (ordered[min(low + 1, len(ordered) - 1)] - ordered[low]) * (at - low)


def _match(costs: list[tuple[float, int, int]], limit: float) -> dict[int, tuple[int, float]]:
    """Ergebnis -> (Wahrheit, Kosten)."""
    out: dict[int, tuple[int, float]] = {}
    used: set[int] = set()
    for cost, truth, found in sorted(costs):
        if cost > limit:
            break
        if truth not in used and found not in out:
            used.add(truth)
            out[found] = (truth, cost)
    return out


def _dist(a: P, b: P) -> float:
    return hypot(a[0] - b[0], a[1] - b[1])


def score(sample: Sample, analysis: Analysis) -> Score:
    plan: Plan = sample.plan
    at = [sample.to_plan(v.x, v.y) for v in analysis.vertices]
    ends = [(at[w.start], at[w.end]) for w in analysis.walls]
    costs = [(min(max(_dist(t.a, p), _dist(t.b, q)), max(_dist(t.a, q), _dist(t.b, p))), i, j)
             for i, t in enumerate(plan.walls) for j, (p, q) in enumerate(ends)]
    hits = _match(costs, WALL_MM)
    out = Score(walls=(len(hits), len(plan.walls), len(ends)))
    out.wall_votes = [(w.confidence, j in hits) for j, w in enumerate(analysis.walls)]
    pairs = [(_dist(plan.walls[i].a, plan.walls[i].b), _dist(*ends[j])) for j, (i, _) in _match(costs, ASSIGN_MM).items()]
    if len(pairs) > 1:
        reference = max(pairs)
        pairs.remove(reference)
        out.lengths = [abs(found * reference[0] / reference[1] - truth) / truth for truth, found in pairs]
    centers = []
    for o in analysis.openings:
        p, q = ends[o.wall]
        w = analysis.walls[o.wall]
        length = _dist((analysis.vertices[w.start].x, analysis.vertices[w.start].y), (analysis.vertices[w.end].x, analysis.vertices[w.end].y))
        t = (o.offset + o.width / 2) / length
        centers.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    placed = _match([(_dist(t.center, c), i, j) for i, t in enumerate(plan.openings) for j, c in enumerate(centers)
                     if t.kind == analysis.openings[j].kind], OPENING_MM)
    out.openings = (len(placed), len(plan.openings), len(centers))
    out.opening_votes = [(o.confidence, j in placed) for j, o in enumerate(analysis.openings)]
    # Raum (nur berichtet): alle Ecken der Wahrheit bis 100 mm getroffen und gleiche Fläche bis 5 %
    found_rooms = [[at[v] for v in r.rings[0]] for r in analysis.rooms]
    good = sum(any(all(any(_dist(c, p) <= WALL_MM for p in ring) for c in room) and abs(_area(ring) / _area(room) - 1) < 0.05
                   for ring in found_rooms) for room in plan.rooms)
    out.rooms = (good, len(plan.rooms), len(found_rooms))
    return out


def _area(ring: list[P]) -> float:
    return abs(sum(ring[k - 1][0] * p[1] - p[0] * ring[k - 1][1] for k, p in enumerate(ring))) / 2


def add(scores: list[Score]) -> Score:
    def total(rows: list[tuple[int, int, int]]) -> tuple[int, int, int]:
        return sum(r[0] for r in rows), sum(r[1] for r in rows), sum(r[2] for r in rows)
    return Score(total([s.walls for s in scores]), total([s.openings for s in scores]), total([s.rooms for s in scores]),
                 [v for s in scores for v in s.lengths], [v for s in scores for v in s.wall_votes],
                 [v for s in scores for v in s.opening_votes])
