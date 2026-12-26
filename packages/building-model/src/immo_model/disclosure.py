"""Hinweise: was gelöscht wurde und unbemerkt wieder da sein könnte (P2-004, ADR-0014).

Ein Konflikt braucht ein Merkmal, das für Gelöschtes spricht. Ein Hinweis entfällt nur mit einem Beleg dagegen: Die
Lage des Laufs ist sicher, die Umgebung der gelöschten Stelle wurde erkannt, und kein neues Element liegt dort oder
bis `MOVED_MM` daneben. Länge und Typ zählen dabei nicht. Als neu gilt auch ein wiedererkanntes Element, das die
gelöschte Stelle überdeckt, sein bestehendes Gegenstück aber nicht (`covers_more`).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from .identity import (
    COMPARE_COST, CONFUSABLE, Run, TooManyComparisons, covers_more, current, gap, observe, resized, same_element,
)
from .model import COLLECTIONS, Building, Deletion, Item, Level, Point, Sighting, replace
from .tolerances import MAX_CANDIDATES, MOVED_MM, SURROUNDINGS_MM


@dataclass(frozen=True)
class Hint:
    deletion: Deletion
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class _New:
    """Neues Element in Koordinaten der Etage der Löschung."""

    id: str
    at: tuple[Point, ...]
    """Hülle; leer bei einem Mass ohne Lage."""
    seen: Sighting
    known: tuple[Sighting, ...] = ()
    """Bestehende Elemente, als deren Wiedererkennung es gilt."""


@dataclass(frozen=True)
class _View:
    """Der Lauf, gesehen von einer Etage aus, auf der gelöscht wurde."""

    new: tuple[tuple[_New, ...], ...]
    """Je möglicher Ausrichtung."""
    unit: float
    known: bool
    """Die Lage steht fest (`Frame.covers` prüft dazu die einzelne Stelle)."""


def _hull(s: Sighting) -> tuple[Point, ...]:
    if not s.geometry:
        return ()
    xs, ys = [p.x for p in s.geometry], [p.y for p in s.geometry]
    return Point(x=min(xs), y=min(ys)), Point(x=max(xs), y=max(ys))


def _apart(a: tuple[Point, ...], b: tuple[Point, ...]) -> int:
    """Abstand je Achse, grösserer von beiden. Hüllen liegen nie weiter auseinander als ihr Inhalt."""
    return max(a[0].x - b[1].x, b[0].x - a[1].x, a[0].y - b[1].y, b[0].y - a[1].y, 0)


class _Views:
    def __init__(self, building: Building, level: Level, items: list[Item], run: Run) -> None:
        self.building, self.level, self.run = building, level, run
        self.items: dict[str, list[Item]] = {}
        for x in items:
            self.items.setdefault(x.type, []).append(x)
        self.views: dict[tuple[str, tuple[str, ...]], _View] = {}

    def of(self, own: Level, group: tuple[str, ...]) -> _View:
        key = (own.id, group)
        if key not in self.views:
            self.views[key] = self._view(own, group)
        return self.views[key]

    def _view(self, own: Level, group: tuple[str, ...]) -> _View:
        run, level = self.run, self.level
        items = [x for kind in group for x in self.items.get(kind, ())]
        metric = own.scale_status.value == level.scale_status.value == "calibrated"
        known, unit = own.id == level.id, 1.0
        placed: list[list[Sighting]] = []
        if not known:
            frame = run.frame(self.building, level, own)
            known, unit = frame.alignment.sure, frame.unit
            for k in range(len(frame.alignment.fits)):
                placed.append([run.onto(self.building, level, x, own)[k] for x in items])
        if own.id == level.id or (metric and not placed):
            # gleiche Etage; sonst nur eine Vermutung, die Fundstellen nennt, aber nichts ausschliesst
            run.spend(COMPARE_COST * len(items))
            index = run.index(level)
            placed = [[observe(level, index, x, count=0) for x in items]]
        return _View(tuple(tuple(self._new(own, items, seen, unit)) for seen in placed), unit, known)

    def _new(self, own: Level, items: list[Item], seen: list[Sighting], unit: float) -> list[_New]:
        """Mit dem, was wiedererkannt wurde. Jedes bestehende Element wird nur einmal wiedererkannt, vom nächsten gleichen."""
        run, cell = self.run, 2 * SURROUNDINGS_MM
        fields: dict[tuple[str, int, int], list[int]] = {}
        for n, s in enumerate(seen):
            if s.geometry:
                a, b = s.geometry[0], s.geometry[-1]
                fields.setdefault((s.element_type, (a.x + b.x) // cell, (a.y + b.y) // cell), []).append(n)
        found: dict[int, list[Sighting]] = {}
        for kind in {s.element_type for s in seen}:
            for old in run.live_units(self.building, own, kind, unit):
                run.spend(1)
                if not old.geometry:
                    continue
                a, b = old.geometry[0], old.geometry[-1]
                x, y = (a.x + b.x) // cell, (a.y + b.y) // cell
                near = [n for i in (x - 1, x, x + 1) for j in (y - 1, y, y + 1) for n in fields.get((kind, i, j), ())]
                run.spend(len(near))
                same = [(gap(seen[n], old), n) for n in near if same_element(seen[n], old)]
                if same:
                    found.setdefault(min(same)[1], []).append(old)
        return [_New(items[n].id, _hull(s), s, tuple(found.get(n, ()))) for n, s in enumerate(seen)]


def _places(building: Building, d: Deletion, run: Run) -> list[Sighting]:
    """Sichtungen und, wenn Bezüge seither verschoben wurden, die heutige Lage."""
    own = next((x for x in building.levels if x.id == d.level_id), None)
    if own is None or d.placement is None:
        return list(d.sightings)
    run.spend(COMPARE_COST + len(own.nodes))
    now = current(own, d, run.index(own))
    return [*d.sightings, *([now] if now is not None and all(now.geometry != x.geometry for x in d.sightings) else [])]


def _open(building: Building, levels: Mapping[str, Level], level: Level, d: Deletion, views: _Views,
          group: tuple[str, ...], skip: Collection[str], run: Run, recheck: bool) -> Hint | None:
    """None: ausgeschlossen."""
    seen_from, clear = 0, True
    ranked: dict[str, int] = {}
    for old in _places(building, d, run):
        own = levels.get(old.level_id)
        if own is None or own.scale_stamp != old.scale_stamp or (recheck and own.id == level.id):
            continue
        view = views.of(own, group)
        place = resized(old, view.unit)
        there = _hull(place)
        run.spend(sum(map(len, view.new)))
        for seen in view.new:
            for x in seen:
                if x.id in skip:
                    continue
                if x.known:
                    if not there or not x.at or _apart(x.at, there) > SURROUNDINGS_MM:
                        continue
                    run.spend(COMPARE_COST)
                    if not covers_more(x.seen, place, x.known):
                        continue
                if not there or not x.at:
                    if not there and not x.at:  # Mass ohne Lage: nur dieselbe Art unterscheidet es
                        clear, ranked[x.id] = False, 0
                    continue
                apart = _apart(x.at, there)
                if apart <= MOVED_MM + SURROUNDINGS_MM:
                    clear = False
                    middle = max(abs(x.at[0].x + x.at[1].x - there[0].x - there[1].x),
                                 abs(x.at[0].y + x.at[1].y - there[0].y - there[1].y)) // 2
                    ranked[x.id] = min(middle, ranked.get(x.id, middle))
        if own.id != level.id and own.scale_status.value != "calibrated" and any(
                x.id not in skip and not x.known for seen in view.new for x in seen):
            clear = False  # Abstände sind dort nur geschätzt: es darf gar nichts Neues dabei sein
        seen_from += 1
        # eine Stelle, die der Lauf nicht sicher zeigt, ist nicht geprüft
        clear &= view.known and (own.id == level.id or not old.geometry
                                 or run.frame(building, level, own).covers(old))
    if seen_from and clear:
        return None
    return Hint(d, tuple(sorted(ranked, key=lambda i: (ranked[i], i))[:MAX_CANDIDATES]))


def open_hints(building: Building, level_id: str, new_ids: Collection[str], settled: Mapping[str, Collection[str]],
               *, limit: int | None = None, recheck: bool = False) -> tuple[Hint, ...]:
    """Löschvermerke, die unter den neuen Elementen dieser Etage wieder da sein könnten.

    `settled`: je Vermerk Elemente, die ihm schon als Konflikt vorgelegt sind; sie zählen nicht, alle anderen schon.
    `recheck`: die Etage bestand schon (Kalibrieren); was auf ihr selbst gelöscht wurde, stand neben ihren Elementen.
    Reicht das Budget nicht, wird genannt, nicht ausgeschlossen."""
    levels = {x.id: x for x in building.levels}
    level = levels.get(level_id)
    if level is None or not building.deletions:
        return ()
    used = {n for w in level.walls for n in (w.start_node, w.end_node)}
    # ein Knoten trägt nur Wände; über die entscheidet deren Vermerk
    items = [x for x in level.items() if x.id in new_ids and not (x.type == "node" and x.id in used)]
    names: dict[str, list[str]] = {}
    for x in items:
        names.setdefault(x.type, []).append(x.id)
    # nur was vorher da war, kann wiedererkannt werden
    before = replace(level, **{name: tuple(x for x in getattr(level, name) if x.id not in new_ids)
                               for name in COLLECTIONS.values()}) if not recheck else level
    run = Run(base=building.model_copy(update={"levels": tuple(before if x is level else x for x in building.levels)}),
              limit=limit)
    views = _Views(building, level, items, run)
    out = []
    exhausted = False
    for d in building.deletions:
        if recheck and d.level_id == level.id:
            continue
        group = CONFUSABLE if d.element_type in CONFUSABLE else (d.element_type,)
        skip = settled.get(d.id, ())
        if all(i in skip for kind in group for i in names.get(kind, ())):
            continue
        hint: Hint | None = Hint(d)
        if not exhausted:
            try:
                hint = _open(building, levels, level, d, views, group, skip, run, recheck)
            except TooManyComparisons:
                exhausted = True
        if hint is not None:
            out.append(hint)
    return tuple(out)
