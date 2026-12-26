"""Regel-Engine: entscheidet allein über Gültigkeit."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations

from immo_model import geometry as g
from immo_model.model import Building
from immo_model.serialization import model_hash

from . import limits as lim
from .catalog import PRICE_AS_OF, items_by_id, materials_by_id
from .model import BudgetReport, HardCode, Orphan, Report, SoftCode, SurfaceTarget, Variant, Violation
from .room import UNIT, Body, Room, Rooms, Solid, body_of

XY = g.XY


def collide(a: Body, b: Body) -> bool:
    """Teppiche liegen unter Möbeln und stossen nur an Teppiche. Sitze passen unter Tischplatten."""
    if not (a.item.flat == b.item.flat and a.pose.z < b.top and b.pose.z < a.top
            and g.prepared_overlap(a.shape, b.shape)):
        return False
    if not ((a.item.underside and b.item.seat) or (b.item.underside and a.item.seat)):
        return True
    return any(low < high2 and low2 < high and g.prepared_overlap(p, q)
               for p, low, high in a.parts() for q, low2, high2 in b.parts())


def hard_violations(room: Room, bodies: Sequence[Body], only: set[str] | None = None) -> list[Violation]:
    """Harte Verstösse; mit `only` nur solche, an denen diese Objekte beteiligt sind."""
    space = room.space.id
    out: list[Violation] = []

    def add(code: HardCode, message: str, ids: tuple[str, ...], elements: tuple[str, ...] = ()) -> None:
        out.append(Violation(severity="hard", code=code, space_id=space, instance_ids=ids, element_ids=elements,
                             message=message))

    chosen = [b for b in bodies if only is None or b.id in only]
    if not room.calibrated:
        for b in chosen:
            add("not_calibrated", "Etage ist nicht kalibriert, Platzierung gesperrt", (b.id,), (room.level.id,))
        return out
    obstacles: tuple[tuple[HardCode, str, list[Solid]], ...] = (
        ("collides_wall", "Steht in einer Wand", room.walls),
        ("collides_fixed", "Kollidiert mit festem Einbau", room.fixed),
        ("collides_stair", "Steht auf einer Treppe", room.stairs),
        ("door_swing", "Steht im Schwenkbereich einer Tür", room.swings))
    for b in chosen:
        for code, message, solids in obstacles:
            hit = sorted({s.id for s in solids if s.hits(b)})
            if hit:
                add(code, message, (b.id,), tuple(hit))
        if b.top > room.height:
            add("too_high", "Höher als der Raum", (b.id,))
        if room.leaves(b):
            add("outside_room", "Liegt nicht vollständig im Raum", (b.id,))
    for a, b in combinations(bodies, 2):
        if (only is None or a.id in only or b.id in only) and collide(a, b):
            add("collides_object", "Kollidiert mit einem anderen Objekt", (a.id, b.id))
    return out


def fits(room: Room, body: Body, others: Sequence[Body]) -> bool:
    """Kurzform von hard_violations für den Solver, billigste Prüfung zuerst."""
    return (room.calibrated and body.top <= room.height
            and not any(collide(body, o) for o in others)
            and not any(s.hits(body) for s in (*room.walls, *room.swings, *room.fixed, *room.stairs))
            and not room.leaves(body))


def cramps(room: Room, body: Body, others: Sequence[Body]) -> bool:
    """Bringt ein neues Objekt einen weichen Verstoss mit sich (ohne Durchgang und Budget)?"""
    everyone = [*others, body]
    if soft_violations(room, everyone, only={body.id}):
        return True
    # andere trifft es nur, wenn ihr Freiraum berührt wird
    near = {o.id for o in others if not body.walkable and any(
        g.prepared_overlap(g.prepare([z]), body.shape) for z in o.access(o.item.clearance))}
    if not near:
        return False
    now = {v.instance_ids for v in soft_violations(room, everyone, near) if v.code == "access_blocked"}
    before = {v.instance_ids for v in soft_violations(room, others, near) if v.code == "access_blocked"}
    return not now <= before


def soft_violations(room: Room, bodies: Sequence[Body], only: set[str] | None = None) -> list[Violation]:
    """Weiche Verstösse ohne Durchgang und Budget; mit `only` nur die dieser Objekte."""
    out: list[Violation] = []

    def add(code: SoftCode, message: str, b: Body, elements: tuple[str, ...] = ()) -> None:
        out.append(Violation(severity="soft", code=code, space_id=room.space.id, instance_ids=(b.id,),
                             element_ids=elements, message=message))

    if not room.calibrated:
        return out
    for b in bodies:
        if b.item.flat or (only is not None and b.id not in only):
            continue
        blocked = sorted({s.id for s in room.doorways if s.hits(b)}) if b.item.mount != "ceiling" else []
        if blocked:
            add("opening_blocked", f"Weniger als {lim.PASSAGE_MM} mm Platz vor Tür oder Durchgang", b, tuple(blocked))
        blocked = sorted({s.id for s in room.windows if s.hits(b)})
        if blocked:
            add("window_blocked", "Verstellt ein Fenster", b, tuple(blocked))
        zones = b.access(b.item.clearance)
        if zones and not any(room.zone_free(z, [o for o in bodies if o.id != b.id]) for z in zones):
            add("access_blocked", f"Weniger als {b.item.clearance} mm Freiraum zur Benutzung", b)
        if b.item.mount == "wall":
            back = b.zone(-b.width / 2, b.depth / 2, b.width / 2, b.depth / 2 + lim.MOUNT_MM)
            if not any(g.prepared_overlap(w.shape, g.prepare([back])) for w in room.walls):
                add("not_mounted", "Hängt nicht an einer Wand", b)
    return out


class Walkway:
    """Rasterprüfung: Kommt man mit 700 mm Breite von jeder Tür zu jeder anderen und an die Möbel?"""

    def __init__(self, room: Room) -> None:
        self.room = room
        x0, y0, x1, y1 = (v // UNIT for v in room.box)
        self.origin = (x0, y0)
        self.nx, self.ny = (x1 - x0) // lim.CELL_MM + 1, (y1 - y0) // lim.CELL_MM + 1
        solids = [s for s in (*room.walls, *room.fixed) if s.low < lim.OVERHEAD_MM and s.high > 0]
        self.active = (room.calibrated and self.nx * self.ny <= lim.MAX_CELLS
                       and len(solids) <= lim.MAX_PASSAGE_BODIES)
        self.blocked: set[XY] = set()
        if self.active:
            for s in solids:
                self._block(self.blocked, s.shape)
            self.doors = {d.id: self._inside(d.shape) for d in room.doorways}
            self.empty = self._components(self.blocked)
            self._known: dict[tuple[object, ...], tuple[set[XY], list[list[XY]]]] = {}

    def _cells(self, box: tuple[int, int, int, int], margin: int) -> list[XY]:
        (x0, y0), c = self.origin, lim.CELL_MM
        a, b = -((x0 + margin - box[0] // UNIT) // c), (box[2] // UNIT + margin - x0) // c
        d, e = -((y0 + margin - box[1] // UNIT) // c), (box[3] // UNIT + margin - y0) // c
        return [(i, j) for i in range(max(0, a), min(self.nx, b + 1)) for j in range(max(0, d), min(self.ny, e + 1))]

    def _footprint(self, b: Body) -> tuple[set[XY], list[list[XY]]]:
        """Gesperrte Zellen und Zellen der Zugangszonen; je Körper einmal berechnet."""
        key = (b.item.id, b.pose, b.width, b.depth)
        if key not in self._known:
            cells: set[XY] = set()
            if not b.walkable:
                self._block(cells, b.shape)
            self._known[key] = cells, [self._inside(g.prepare([z])) for z in b.access(lim.PASSAGE_MM)]
        return self._known[key]

    def _block(self, blocked: set[XY], shape: g.Prepared) -> None:
        radius = (lim.PASSAGE_MM - lim.CELL_MM) // 2
        # Kanten stehen in doppelten Koordinaten
        lines = [(a[0] / 2 / UNIT, a[1] / 2 / UNIT, b[0] / 2 / UNIT, b[1] / 2 / UNIT) for a, b in shape[1]]
        for cell in self._cells(shape[0], radius):
            if cell in blocked:
                continue
            x, y = self.origin[0] + cell[0] * lim.CELL_MM, self.origin[1] + cell[1] * lim.CELL_MM
            inside = False
            for ax, ay, bx, by in lines:
                dx, dy = bx - ax, by - ay
                t = min(1.0, max(0.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
                if (ax + t * dx - x) ** 2 + (ay + t * dy - y) ** 2 < radius * radius:
                    inside = True
                    break
                if (ay > y) != (by > y) and x < ax + (y - ay) * dx / dy:
                    inside = not inside
            if inside:
                blocked.add(cell)

    def _components(self, blocked: set[XY]) -> dict[XY, int]:
        """Von den Öffnungen aus erreichbare Zellen, je zusammenhängendem Gebiet nummeriert."""
        out: dict[XY, int] = {}
        for number, door in enumerate(self.doors.values()):
            stack = [c for c in door if c not in blocked and c not in out]
            while stack:
                cell = stack.pop()
                if cell in out:
                    continue
                # zwei getrennte Gebiete vor derselben Tür zählen als eines: man steht in der Tür
                out[cell] = number
                i, j = cell
                stack += [(p, q) for p in (i - 1, i, i + 1) for q in (j - 1, j, j + 1)
                          if 0 <= p < self.nx and 0 <= q < self.ny and (p, q) not in blocked and (p, q) not in out]
        return out

    def _inside(self, shape: g.Prepared) -> list[XY]:
        ring = [a for a, _ in shape[1]]
        s = 2 * UNIT
        out = []
        for i, j in self._cells(shape[0], 0):
            p = ((self.origin[0] + i * lim.CELL_MM) * s, (self.origin[1] + j * lim.CELL_MM) * s)
            if g.strictly_inside(p, ring) or any(g.on_segment(p, *e) for e in shape[1]):
                out.append((i, j))
        return out

    def violations(self, bodies: Sequence[Body]) -> list[Violation]:
        room = self.room
        if not self.active or not room.doorways or not bodies:
            return []
        blocked = self.blocked.union(*(self._footprint(b)[0] for b in bodies))
        now = self._components(blocked)
        out: list[Violation] = []

        def areas(reached: dict[XY, int], cells: list[XY]) -> set[int]:
            return {reached[c] for c in cells if c in reached}

        ways = {name: (areas(self.empty, cells), areas(now, cells)) for name, cells in self.doors.items()}
        cut = sorted({i for (a, (free_a, now_a)), (b, (free_b, now_b)) in combinations(ways.items(), 2)
                      if free_a & free_b and not now_a & now_b for i in (a, b)})
        if cut:
            out.append(Violation(severity="soft", code="passage_narrow", space_id=room.space.id, element_ids=tuple(cut),
                                 message=f"Weg zwischen Türen schmaler als {lim.PASSAGE_MM} mm"))
        for b in bodies:
            zones = self._footprint(b)[1]
            if zones and any(areas(self.empty, z) for z in zones) and not any(areas(now, z) for z in zones):
                out.append(Violation(severity="soft", code="passage_narrow", space_id=room.space.id,
                                     instance_ids=(b.id,), message=f"Zugang schmaler als {lim.PASSAGE_MM} mm"))
        return out


def surface_exists(room: Room, target: SurfaceTarget) -> bool:
    if target.surface == "wall":
        return any((f.wall_id, f.side) == (target.wall_id, target.side) for f in room.faces)
    return target.slab_id is None or any(
        s.id == target.slab_id and s.kind.value == target.surface for s in room.level.slabs)


def budget_report(variant: Variant, locked: bool) -> BudgetReport:
    items = [items_by_id()[o.item_id] for _, o in variant.objects() if o.item_id in items_by_id()]
    limit = variant.budget.limit if variant.budget else None
    if locked:
        return BudgetReport(status="locked", limit=limit, price_as_of=PRICE_AS_OF)
    low, high = sum(i.price.low for i in items), sum(i.price.high for i in items)
    status = "none" if limit is None else "over" if low > limit else "tight" if high > limit else "ok"
    return BudgetReport.model_validate(
        {"status": status, "limit": limit, "low": low, "high": high, "price_as_of": PRICE_AS_OF})


def orphans(variant: Variant, rooms: Rooms) -> list[Orphan]:
    out: list[Orphan] = []
    for space_id, design in variant.rooms.items():
        room = rooms.get(space_id)
        if room is None:
            out.append(Orphan(kind="space", space_id=space_id, reference=space_id))
        for o in design.objects():
            if o.item_id not in items_by_id():
                out.append(Orphan(kind="item", space_id=space_id, instance_id=o.id, reference=o.item_id))
        used = [(f.id, f.params.material_id) for f in design.furniture]
        for name, material in (*used, *((None, s.material_id) for s in design.surfaces)):
            if material is not None and material not in materials_by_id():
                out.append(Orphan(kind="material", space_id=space_id, instance_id=name, reference=material))
        for s in design.surfaces:
            if room is not None and not surface_exists(room, s.target):
                out.append(Orphan(kind="surface", space_id=space_id,
                                  reference=s.target.wall_id or s.target.slab_id or s.target.surface))
    return out


def bodies_in(variant: Variant, space_id: str) -> list[Body]:
    design = variant.rooms.get(space_id)
    return [b for o in design.objects() if (b := body_of(o)) is not None] if design else []


def check(variant: Variant, building: Building) -> Report:
    rooms = Rooms(building)
    hard: list[Violation] = []
    soft: list[Violation] = []
    notes: list[str] = []
    locked = not any(level.scale_status.value == "calibrated" for level in building.levels)
    for space_id in variant.rooms:
        room, bodies = rooms.get(space_id), bodies_in(variant, space_id)
        if room is None or not bodies:
            continue
        locked = locked or not room.calibrated
        hard += hard_violations(room, bodies)
        soft += soft_violations(room, bodies)
        if room.calibrated:
            way = Walkway(room)
            soft += way.violations(bodies)
            if not way.active:
                notes.append(f"Durchgang in {space_id} nicht geprüft: Raum zu gross oder zu komplex"[:200])
    budget = budget_report(variant, locked)
    if budget.status in ("over", "tight"):
        text = "Budget überschritten" if budget.status == "over" else "Budget reicht nicht für die obere Preisspanne"
        soft.append(Violation(severity="soft", code="budget", message=text))
    lost = orphans(variant, rooms)
    stale = building.id != variant.building_id or model_hash(building) != variant.building_hash
    return Report(valid=not hard and not lost and not stale, stale=stale, hard=tuple(hard), soft=tuple(soft),
                  orphans=tuple(lost), budget=budget, notes=tuple(notes))
