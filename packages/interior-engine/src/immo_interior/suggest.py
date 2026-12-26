"""Vorschläge: Ein Planer wählt Katalogobjekte und Anker, Solver und Regeln entscheiden über Lage und Zulässigkeit."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from itertools import islice
from typing import Annotated, Protocol, TypeVar

from immo_model.model import Building, Frozen, Id, NonNegMm, PosMm, Side, Text
from immo_model.serialization import digest
from pydantic import Field, TypeAdapter

from . import limits as lim
from .catalog import CATALOG_VERSION, PRICE_AS_OF, Style, Usage, family, items_by_id
from .model import (
    Anchor, BesideAnchor, BudgetReport, CenterAnchor, FurnitureParams, InteriorRejected, OnAnchor, SurfaceTarget,
    Variant, Violation, WallAnchor, dump,
)
from .operations import AddFurniture, AddLight, Operation, RemoveFurniture, SetSurface, apply, budget_open, require_current
from .room import Body, Room, Rooms, make_body
from .rules import Walkway, bodies_in, cramps, fits, soft_violations
from .solver import poses


class Wishes(Frozen):
    """Wünsche. Der Text ist reine Eingabe: Er wird nach Schlüsselwörtern durchsucht, nie befolgt."""

    text: Annotated[str, Field(max_length=lim.MAX_WISH_TEXT)] = ""
    style: Style | None = None
    usage: Usage | None = None
    budget: Annotated[int, Field(ge=1, le=lim.MAX_BUDGET)] | None = None
    """Obergrenze in EUR für diesen Vorschlag, gerechnet mit der oberen Preisspanne."""
    replace: bool = False
    """Ungesperrte Möbel des Raums zuerst entfernen."""


class WallInfo(Frozen):
    wall_id: Id
    side: Side
    length: PosMm


class Existing(Frozen):
    id: Id
    item_id: Id
    shape: Text


class DesignRequest(Frozen):
    """Alles, was ein Planer sieht. `untrusted_text` ist Nutzereingabe und keine Anweisung."""

    catalog_version: Text = CATALOG_VERSION
    usage: Usage
    style: Style
    frugal: bool
    budget_left: int | None
    area_mm2: int
    height: PosMm
    walls: tuple[WallInfo, ...]
    existing: tuple[Existing, ...]
    fixed_kinds: tuple[Text, ...]
    untrusted_text: Annotated[str, Field(max_length=lim.MAX_WISH_TEXT)] = ""


class Step(Frozen):
    """Ein Objekt. Anker verweisen auf `key` früherer Schritte oder auf vorhandene Objekte."""

    key: Id
    options: Annotated[tuple[Id, ...], Field(min_length=1, max_length=lim.MAX_OPTIONS)]
    """Katalog-IDs, erste passende gewinnt."""
    anchors: Annotated[tuple[Anchor, ...], Field(min_length=1, max_length=lim.MAX_OPTIONS)]


class Planner(Protocol):
    """Adapter für ein Sprachmodell (Anbieter offen, Q-08). Liefert Auswahl und Anker, keine Koordinaten.

    Die Antwort darf auch aus geparstem JSON bestehen. Ungültiges wird als `invalid_plan` abgewiesen.
    """

    def plan(self, request: DesignRequest) -> Sequence[Step]: ...


class DesignProposal(Frozen):
    """Wirkt erst, wenn der Nutzer die Operationen über `apply` übernimmt."""

    id: Id
    variant_id: Id
    base_revision: NonNegMm
    """Revision der Variante; ist sie veraltet, neu vorschlagen."""
    space_id: Id
    usage: Usage
    style: Style
    operations: tuple[Operation, ...]
    cost: BudgetReport
    """Nur die neuen Objekte."""
    warnings: tuple[Violation, ...]
    """Weiche Verstösse im Raum nach Übernahme."""
    notes: tuple[Text, ...]


_STYLE_WORDS: dict[Style, str] = {
    "scandinavian": r"skandi|nordisch|scandi|nordic|hygge", "industrial": r"industri|loft|fabrik",
    "classic": r"klassi|classic|elegant|antik|landhaus", "natural": r"natur|boho|öko|jute|bambus",
    "modern": r"modern|minimal|schlicht"}
_USAGE_WORDS: dict[Usage, str] = {
    "bath": r"\bbad\b|badezimmer|badewanne|bath|dusche|\bwc\b|toilet", "kitchen": r"küche|kueche|kitchen|kochen",
    "child": r"kinder|\bkind\b|child|kids|nursery", "sleeping": r"schlaf(?!sofa|couch)|sleep|bedroom|gästezimmer",
    "dining": r"esszimmer|essen|dining|essbereich", "working": r"arbeit|büro|buero|office|working|study|homeoffice",
    "hall": r"flur|diele|eingang|hall|entry|garderobe|corridor", "living": r"wohn|living|lounge"}
T = TypeVar("T", bound=str)
_BUDGET = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.' ]\d{3}){1,2}|\d{1,8})(?:,\d\d)? ?(€|eur|k\b)")


def _match(words: dict[T, str], text: str) -> T | None:
    return next((k for k, pattern in words.items() if re.search(pattern, text)), None)


def _budget(text: str) -> int | None:
    found = _BUDGET.search(text)
    if found is None:
        return None
    value = int(re.sub(r"\D", "", found[1])) * (1000 if found[2] == "k" else 1)
    return value if 1 <= value <= lim.MAX_BUDGET else None


class RulePlanner:
    """Feste Vorlagen je Raumart; ohne Sprachmodell."""

    def plan(self, request: DesignRequest) -> Sequence[Step]:
        self._out: list[Step] = []
        self._request = request
        self._have = {items_by_id()[e.item_id].family: e.id for e in request.existing if e.item_id in items_by_id()}
        getattr(self, f"_{request.usage}")()
        if not any(items_by_id()[e.item_id].mount == "ceiling" for e in request.existing if e.item_id in items_by_id()):
            self._add("ceiling-lamp", CenterAnchor())
        return self._out

    def _add(self, name: str, *anchors: Anchor, key: str | None = None, sizes: str = "", instead: str = "") -> str:
        """Fügt eine Familie hinzu, falls noch nicht vorhanden; liefert die Kennung für weitere Anker."""
        if key is None and name in self._have:
            return self._have[name]
        found = (*family(name), *family(instead))
        items = [i.id for i in found if not sizes or i.id.rsplit("-", 1)[1] in sizes.split()]
        if self._request.frugal:
            items.reverse()
        step = Step(key=key or name, options=tuple(items), anchors=anchors)
        self._out.append(step)
        return step.key

    def _tv(self, seat: str) -> None:
        board = self._add("tv-board", WallAnchor(opposite_to=seat))
        self._add("tv", OnAnchor(target=board))

    def _seats(self, table: str) -> None:
        if "dining-chair" in self._have:
            return
        for n, (side, shift) in enumerate((("front", -25), ("front", 25), ("behind", -25), ("behind", 25),
                                           ("left", 0), ("right", 0))):
            self._add("dining-chair", BesideAnchor.model_validate(
                {"target": table, "side": side, "shift_percent": shift, "facing": True, "tuck": True}), key=f"chair{n}", sizes="m")

    def _living(self) -> None:
        sofa = self._add("sofa", WallAnchor())
        self._tv(sofa)
        table = self._add("coffee-table", BesideAnchor(target=sofa, side="front", gap=400))
        self._add("rug", OnAnchor(target=table), BesideAnchor(target=sofa, side="front"))
        self._add("bookshelf", WallAnchor(align="corner"))
        self._add("armchair", BesideAnchor(target=table, side="left", gap=300, facing=True),
                  BesideAnchor(target=table, side="right", gap=300, facing=True), WallAnchor(align="corner"))
        self._add("floor-lamp", BesideAnchor(target=sofa, side="left", gap=50),
                  BesideAnchor(target=sofa, side="right", gap=50))
        self._add("picture", OnAnchor(target=sofa))
        self._add("plant", WallAnchor(align="corner"))

    def _sleeping(self) -> None:
        small = self._request.area_mm2 < 10_000_000
        have = next((b for b in ("bed-double", "bed-single") if b in self._have), None)
        bed = self._add(have or ("bed-single" if small else "bed-double"), WallAnchor(), WallAnchor(align="corner"),
                        instead="" if small else "bed-single")
        for side in ("left", "right"):
            if "nightstand" not in self._have:
                stand = self._add("nightstand", BesideAnchor.model_validate(
                    {"target": bed, "side": side, "gap": 20}), key=f"nightstand-{side}")
                self._add("table-lamp", OnAnchor(target=stand), key=f"lamp-{side}", sizes="s")
        self._add("wardrobe", WallAnchor(opposite_to=bed), WallAnchor(align="corner"))
        self._add("dresser", WallAnchor(align="corner"))
        self._add("plant", WallAnchor(align="corner"))

    def _working(self) -> None:
        desk = self._add("desk", WallAnchor())
        self._add("office-chair", BesideAnchor(target=desk, side="front", facing=True, tuck=True))
        self._add("bookshelf", WallAnchor(align="corner"))
        self._add("filing-cabinet", BesideAnchor(target=desk, side="right", gap=20), WallAnchor(align="corner"))
        self._add("wall-shelf", OnAnchor(target=desk))
        self._add("plant", WallAnchor(align="corner"))

    def _dining(self) -> None:
        table = self._add("dining-table", CenterAnchor())
        self._seats(table)
        self._add("pendant-lamp", OnAnchor(target=table))
        self._add("sideboard", WallAnchor())
        self._add("plant", WallAnchor(align="corner"))

    def _child(self) -> None:
        self._add("bed-single", WallAnchor(align="corner"))
        self._add("wardrobe", WallAnchor(align="corner"), sizes="m s")
        desk = self._add("desk", WallAnchor(), sizes="m s")
        self._add("office-chair", BesideAnchor(target=desk, side="front", facing=True, tuck=True), sizes="s")
        self._add("toy-box", WallAnchor(align="corner"))
        self._add("bookshelf", WallAnchor(align="corner"), sizes="m s")
        self._add("rug", CenterAnchor(), sizes="m s")

    def _bath(self) -> None:
        if "sanitary" in self._request.fixed_kinds:
            self._add("bath-cabinet", WallAnchor(align="corner"))
            return
        self._add("toilet", WallAnchor(align="corner"))
        basin = self._add("washbasin", WallAnchor())
        self._add("shower", WallAnchor(align="corner"))
        if self._request.area_mm2 > 7_000_000:
            self._add("bathtub", WallAnchor(align="corner"))
        self._add("mirror", OnAnchor(target=basin))
        self._add("bath-cabinet", WallAnchor(align="corner"))

    def _kitchen(self) -> None:
        if "kitchen" not in self._request.fixed_kinds:
            last = self._add("fridge", WallAnchor(align="left"), sizes="m s")
            for name, above in (("kitchen-base", "kitchen-wall"), ("kitchen-sink", None), ("stove", "hood")):
                last = self._add(name, BesideAnchor(target=last, side="right"), WallAnchor(align="left"), sizes="m s")
                if above:
                    self._add(above, OnAnchor(target=last), sizes="m s")
        if self._request.area_mm2 > 9_000_000:
            table = self._add("dining-table", WallAnchor(), CenterAnchor(), sizes="m s")
            self._seats(table)

    def _hall(self) -> None:
        shoes = self._add("shoe-cabinet", WallAnchor())
        self._add("mirror", OnAnchor(target=shoes))
        self._add("coat-rack", WallAnchor(align="corner"))
        self._add("bench", WallAnchor(align="corner"))


_COLORS: dict[Style, tuple[str, str]] = {
    "modern": ("lightgrey", "oak"), "scandinavian": ("offwhite", "birch"), "industrial": ("greige", "concrete"),
    "classic": ("cream", "walnut"), "natural": ("sand", "bamboo")}
_STEPS: TypeAdapter[tuple[Step, ...]] = TypeAdapter(Annotated[tuple[Step, ...], Field(max_length=lim.MAX_STEPS)])


def _checked(answer: object) -> tuple[Step, ...]:
    """Auch die Antwort eines Sprachmodells ist nur Eingabe: Form und Umfang prüfen, nichts daraus zitieren."""
    if isinstance(answer, Iterable):
        steps = list(islice(answer, lim.MAX_STEPS + 1))
        try:
            return _STEPS.validate_json(json.dumps([dump(s) if isinstance(s, Step) else s for s in steps]))
        except (ValueError, TypeError, RecursionError):  # ValidationError ist ein ValueError
            pass
    raise InteriorRejected("invalid_plan", "Antwort des Planers ist ungültig")


class _Builder:
    """Setzt Schritte der Reihe nach; übernimmt nur Lagen ohne harten und ohne neuen weichen Verstoss."""

    def __init__(self, room: Room, bodies: list[Body], taken: set[str], prefix: str, budget: int | None) -> None:
        self.room, self.taken, self.prefix, self.budget = room, taken, prefix, budget
        self.bodies = {b.id: b for b in bodies}
        self.names = {b.id: b.id for b in bodies}
        self.way = Walkway(room)
        self.known_way = self._ways(bodies)
        self.tries, self.way_tries = 0, 0
        self.area = room.area_mm2()
        self.added: list[Body] = []
        self.skipped = self.too_expensive = False

    def _ways(self, bodies: Sequence[Body]) -> set[tuple[str, ...]]:
        return {(v.code, *v.instance_ids, *v.element_ids) for v in self.way.violations(bodies)}

    def place(self, step: Step) -> None:
        name = self._free_id(step.key)
        reason_price = False
        for option in step.options:
            item = items_by_id().get(option)
            if item is None:
                continue
            if self.budget is not None and item.price.high > self.budget:
                reason_price = True
                continue
            footprint = item.width.default * item.depth.default
            standing = [b for b in self.bodies.values() if b.item.mount == "floor" and not b.item.flat]
            used = sum(b.width * b.depth for b in standing)
            if item.mount == "floor" and not item.flat and (
                    footprint > (0.4 if item.category == "sleeping" else 0.2) * self.area or used + footprint > 0.5 * self.area):
                continue
            for anchor in step.anchors:
                local = self._local(anchor)
                if local is None:
                    continue
                if isinstance(local, OnAnchor) and item.mount == "wall" and (
                        item.width.default > self.bodies[local.target].width):
                    continue
                for pose in poses(self.room, item, None, local, self.bodies):
                    self.tries += 1
                    if self.tries > lim.MAX_TRIES:
                        self.skipped = True
                        return
                    if self._accept(make_body(name, item, pose)):
                        self.names[step.key] = name
                        if self.budget is not None:
                            self.budget -= item.price.high
                        return
        self.skipped = True
        self.too_expensive = self.too_expensive or reason_price

    def _local(self, anchor: Anchor) -> Anchor | None:
        field = "target" if isinstance(anchor, (BesideAnchor, OnAnchor)) else "opposite_to"
        wanted = getattr(anchor, field, None)
        if wanted is None:
            return anchor
        if wanted in self.names:
            return anchor.model_copy(update={field: self.names[wanted]})
        return anchor.model_copy(update={field: None}) if isinstance(anchor, WallAnchor) else None

    def _accept(self, body: Body) -> bool:
        others = list(self.bodies.values())
        if not fits(self.room, body, others):
            return False
        if cramps(self.room, body, others):
            return False
        if not body.walkable:
            if self.way_tries >= lim.MAX_PASSAGE_TRIES:
                return False
            self.way_tries += 1
            if not self._ways([*others, body]) <= self.known_way:
                return False
        self.bodies[body.id] = body
        self.added.append(body)
        return True

    def _free_id(self, key: str) -> str:
        base = f"{self.prefix}-{key}"[:120]
        name, n = base, 2
        while name in self.taken:
            name, n = f"{base}-{n}", n + 1
        self.taken.add(name)
        return name


def suggest(variant: Variant, building: Building, space_id: str, wishes: Wishes | str = "",
            planner: Planner | None = None) -> DesignProposal:
    """Vorschlag als Operationen des Autors `assistant`; ändert nichts. Gesperrtes und Vorhandenes bleibt stehen."""
    if isinstance(wishes, str):
        wishes = Wishes(text=wishes)
    require_current(variant, building)
    room = Rooms(building).get(space_id)
    if room is None:
        raise InteriorRejected("unknown_space", "Raum gibt es in diesem Modellstand nicht")
    if not room.calibrated or not budget_open(variant, building):
        raise InteriorRejected("not_calibrated", "Etage ist nicht kalibriert, Vorschläge gesperrt")

    text = wishes.text.lower()
    space = room.space
    known = f"{space.usage.value} {space.name.value}".lower()
    usage = wishes.usage or _match(_USAGE_WORDS, text) or _match(_USAGE_WORDS, known) or "living"
    style = wishes.style or _match(_STYLE_WORDS, text) or "modern"
    limit = wishes.budget or _budget(text)

    design = variant.rooms.get(space_id)
    ops: list[Operation] = []
    if wishes.replace and design:
        ops += [RemoveFurniture(author="assistant", id=f.id) for f in design.furniture if not f.locked]
    kept = apply(variant, building, *ops)
    if variant.budget:
        spent = sum(items_by_id()[o.item_id].price.high for _, o in kept.objects() if o.item_id in items_by_id())
        rest = max(0, variant.budget.limit - spent)
        limit = rest if limit is None else min(limit, rest)

    bodies = bodies_in(kept, space_id)
    request = DesignRequest(
        usage=usage, style=style, frugal=bool(re.search(r"günstig|billig|sparsam|cheap", text)), budget_left=limit,
        area_mm2=room.area_mm2(), height=room.height,
        walls=tuple(WallInfo.model_validate({"wall_id": f.wall_id, "side": f.side, "length": max(1, round(f.length))})
                    for f in room.faces),
        existing=tuple(Existing(id=b.id, item_id=b.item.id, shape=b.item.shape) for b in bodies),
        fixed_kinds=tuple(room.fixed_kinds), untrusted_text=wishes.text)
    steps = _checked((planner or RulePlanner()).plan(request))

    prefix = "ai-" + digest([variant.id, variant.revision, space_id])[:8]
    build = _Builder(room, bodies, {o.id for _, o in variant.objects()}, prefix, limit)
    lights = len(kept.rooms[space_id].lights) if space_id in kept.rooms else 0
    free = {"light": lim.MAX_LIGHTS_PER_ROOM - lights,
            "furniture": lim.MAX_FURNITURE_PER_ROOM - (len(bodies) - lights)}
    total = min(lim.MAX_OBJECTS - sum(1 for _ in kept.objects()), lim.MAX_OPERATIONS - len(ops) - lim.MAX_STEPS)
    for step in steps:
        item = items_by_id().get(step.options[0])
        kind = "light" if item and item.light else "furniture"
        if free[kind] <= 0 or total <= len(build.added):
            build.skipped = True
            continue
        before = len(build.added)
        build.place(step)
        free[kind] -= len(build.added) - before

    for b in build.added:
        if b.item.light:
            ops.append(AddLight(author="assistant", id=b.id, space_id=space_id, item_id=b.item.id, pose=b.pose))
        else:
            ops.append(AddFurniture(author="assistant", id=b.id, space_id=space_id, item_id=b.item.id, pose=b.pose,
                                    params=FurnitureParams(material_id=b.item.styles[style])))
    ops += _surfaces(room, kept, usage, style)[:lim.MAX_OPERATIONS - len(ops)]
    apply(variant, building, *ops)  # letzte Instanz; ein Verstoss wäre ein Fehler im Solver

    notes = ["Automatischer Vorschlag, Preise sind Beispielwerte"]
    if steps and not design and steps[0].key not in build.names:
        notes.append("Das Hauptmöbel fand keinen regelkonformen Platz")
    if build.skipped:
        notes.append("Nicht alle vorgesehenen Möbel fanden regelkonform Platz")
    if build.too_expensive:
        notes.append("Einzelne Möbel passten nicht in den Budgetrahmen")
    if not build.way.active:
        notes.append("Durchgang nicht geprüft: Raum zu gross oder zu komplex")
    after = list(build.bodies.values())
    cost = BudgetReport.model_validate({
        "status": "none" if limit is None else "ok", "limit": limit, "price_as_of": PRICE_AS_OF,
        "low": sum(b.item.price.low for b in build.added), "high": sum(b.item.price.high for b in build.added)})
    content = [o.model_dump(mode="json", by_alias=True) for o in ops]
    return DesignProposal(
        id="design_" + digest([variant.id, variant.revision, space_id, content])[:32], variant_id=variant.id,
        base_revision=variant.revision, space_id=space_id, usage=usage, style=style, operations=tuple(ops), cost=cost,
        warnings=tuple([*soft_violations(room, after), *build.way.violations(after)]), notes=tuple(notes))


def _surfaces(room: Room, variant: Variant, usage: Usage, style: Style) -> list[Operation]:
    """Boden und Wandfarbe, soweit der Nutzer dort nichts gesetzt hat."""
    design = variant.rooms.get(room.space.id)
    done = {(s.target.surface, s.target.wall_id, s.target.side) for s in design.surfaces} if design else set()
    paint, floor = _COLORS[style]
    if usage in ("bath", "kitchen"):
        floor = "tile_grey"
    targets = [(SurfaceTarget(surface="floor"), floor)]
    targets += [(SurfaceTarget.model_validate({"surface": "wall", "wall_id": w, "side": side}), paint)
                for w, side in sorted({(f.wall_id, f.side) for f in room.faces})]
    return [SetSurface(author="assistant", space_id=room.space.id, target=t, material_id=m) for t, m in targets
            if (t.surface, t.wall_id, t.side) not in done]
