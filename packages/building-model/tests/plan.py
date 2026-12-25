"""Unregelmässiger Grundriss, der sich mit neuen IDs, anderem Ursprung, Drehung und Massstab erneut erkennen lässt."""

from collections.abc import Callable
from math import cos, radians, sin
from typing import Any

from immo_model import (
    AddElement, AddSource, History, Proposal, Source, accept_proposal, commit, new_history, replace,
)
from immo_model.model import Mm, Sourced
from support import AT, USER, level, meta, node, opening, space, wall

XS = [0, 3700, 6100, 9800, 12_900]
YS = [0, 3100, 7300, 9000]
Place = Callable[[int, int], tuple[int, int]]


def shifted(dx: int, dy: int) -> Place:
    return lambda x, y: (x + dx, y + dy)


def turned(dx: int, dy: int) -> Place:
    return lambda x, y: (dx - y, dy + x)


def rotated(degrees: int, dx: int = 0, dy: int = 0) -> Place:
    c, s = cos(radians(degrees)), sin(radians(degrees))
    return lambda x, y: (round(c * x - s * y) + dx, round(s * x + c * y) + dy)


def scaled(percent: int, dx: int = 0) -> Place:
    return lambda x, y: (x * percent // 100 + dx, y * percent // 100)


def jitter(seed: int, amount: int, inner: Place = shifted(0, 0)) -> Place:
    def place(x: int, y: int) -> tuple[int, int]:
        a, b = inner(x, y)
        h = (x * 7919 + y * 104_729 + seed * 1_299_709) % 1_000_003
        return a + h % (2 * amount + 1) - amount, b + h // 1000 % (2 * amount + 1) - amount
    return place


def plan(tag: str = "", place: Place = shifted(0, 0), source: str | None = "plan", size: int = 100,
         xs: list[int] = XS, ys: list[int] = YS) -> dict[str, Any]:
    """Elemente mit logischem Namen; technische ID ist tag + Name."""
    out: dict[str, Any] = {}
    for i, x in enumerate(xs):
        for j, y in enumerate(ys):
            out[f"n{i}_{j}"] = node(f"{tag}n{i}_{j}", *place(x, y))
    for i, x in enumerate(xs):
        for j, y in enumerate(ys):
            for name, a, b, length in ((f"h{i}_{j}", i + 1, j, xs[i + 1] - x if i + 1 < len(xs) else 0),
                                       (f"v{i}_{j}", i, j + 1, ys[j + 1] - y if j + 1 < len(ys) else 0)):
                if length:
                    out[name] = wall(f"{tag}{name}", f"{tag}n{i}_{j}", f"{tag}n{a}_{b}")
                    # je Wand eigene Lage der Tür, überall dieselbe Normbreite
                    offset = (300 + 110 * ((3 * i + 5 * j + len(out)) % 5)) * size // 100
                    out[f"o_{name}"] = opening(f"{tag}o_{name}", f"{tag}{name}", offset, 900 * size // 100)
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            loop = [(f"{tag}h{i}_{j}", f"{tag}n{i}_{j}", f"{tag}n{i + 1}_{j}"),
                    (f"{tag}v{i + 1}_{j}", f"{tag}n{i + 1}_{j}", f"{tag}n{i + 1}_{j + 1}"),
                    (f"{tag}h{i}_{j + 1}", f"{tag}n{i + 1}_{j + 1}", f"{tag}n{i}_{j + 1}"),
                    (f"{tag}v{i}_{j}", f"{tag}n{i}_{j + 1}", f"{tag}n{i}_{j}")]
            room = space(f"{tag}s{i}_{j}", loop)
            sides = ("left", "left", "right", "right")
            ring = tuple(s.model_copy(update={"side": side}) for s, side in zip(room.boundary.value[0], sides))
            out[f"s{i}_{j}"] = room.model_copy(update={"boundary": room.boundary.model_copy(update={"value": (ring,)})})
    return {k: from_source(v, source) for k, v in out.items()}


def from_source(element: Any, source: str | None) -> Any:
    provenance = element.existence.provenance.model_copy(update={"source_id": source})
    return element.model_copy(update={"existence": element.existence.model_copy(update={"provenance": provenance})})


def storey(i: str, index: int, scale: str = "calibrated") -> Any:
    return replace(level(i, scale), index=Sourced[int](value=index, **meta()),
                   elevation=Sourced[Mm](value=index * 2800, **meta()))


def run(history: History, parts: list[Any], level_id: str = "L1", new_level: Any = None, base: str | None = None,
        scale: str = "calibrated") -> tuple[History, Proposal]:
    """Ein Rekonstruktionslauf, vom Nutzer als Ganzes übernommen."""
    base = base or history.head.id
    who: dict[str, Any] = {"author": "pipeline", "base_revision": base, "at": AT}
    ops = [AddElement(element=new_level, **who)] if new_level is not None else []
    ops += [AddElement(element=p, level_id=level_id, **who) for p in parts]
    proposal = Proposal.model_validate(
        {"id": "p", "base_revision": base, "author": "pipeline", "operations": tuple(ops), "scale": scale})
    return accept_proposal(history, proposal, user_id="u1", base_revision=history.head.id)


def house() -> History:
    history = new_history("b1", "Haus")
    for i in ("plan", "photo", "video"):
        history = commit(history, AddSource(source=Source(id=i, kind="other"), base_revision=history.head.id, **USER))
    history, done = run(history, list(plan().values()), new_level=storey("L1", 0))
    assert done.status == "accepted", [o for o in done.outcomes if o.result != "applied"][:3]
    return history
