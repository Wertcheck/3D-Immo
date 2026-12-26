"""Testserver für die Web-App: dieselben Routen, Formen und Fehler wie services/api, aber alles im Speicher.

Modell, Einrichtung, Übernahme und Exporte rechnen die reinen Funktionen aus immo_api; Anfragen prüfen deren Schemata.
Rechte, Kontingente, Anmeldung und Dateiprüfung sind vereinfacht. Nie für einen Betrieb.
`contract.spec.cjs` vergleicht die Antworten mit der echten API.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
#: Andere Fassungen als die dieser Arbeitskopie: IMMO_PACKAGES (packages/), IMMO_SERVICES (services/)
PACKAGES = Path(os.environ.get("IMMO_PACKAGES") or ROOT / "packages")
SERVICES = Path(os.environ.get("IMMO_SERVICES") or ROOT / "services")
FLOORPLAN = SERVICES / "workers/floorplan"
sys.path[:0] = [*(str(PACKAGES / f"{p}/src") for p in ("building-model", "geometry", "interior-engine")),
                str(SERVICES / "api/src"), str(FLOORPLAN / "src")]

import immo_interior as interior  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import Depends, FastAPI, Query, Request, Response  # noqa: E402
from immo_api import designing, modeling, problems, proposing  # noqa: E402
from immo_api.analyses import _display  # noqa: E402
from immo_api.assets import Asset, AssetIn  # noqa: E402
from immo_api.building import OperationsIn, RestoreIn, UndoIn  # noqa: E402
from immo_api.designs import MEDIA, DesignOperationsIn, SuggestIn  # noqa: E402
from immo_api.idempotency import IdempotencyKey  # noqa: E402
from immo_api.identity import RoleIn  # noqa: E402
from immo_api.problems import Problem, not_found  # noqa: E402
from immo_api.schemas import FILE_HEADERS, Limit, NameIn, Schema  # noqa: E402
from immo_api.shares import Share, ShareIn, SharedView  # noqa: E402
from immo_floorplan import Analysis, PlanRejected, analyze_image  # noqa: E402
from immo_model.history import History, Proposal, Revision, accept_proposal, unchecked_deletions  # noqa: E402
from immo_model.model import Meta, Provenance  # noqa: E402
from immo_model.operations import SetAttribute  # noqa: E402
from pydantic import Field  # noqa: E402

Json = dict[str, Any]
app = FastAPI(redirect_slashes=False)
problems.install(app)

orgs: dict[str, Json] = {}
members: dict[str, dict[str, str]] = defaultdict(dict)
users: dict[str, str] = {}
projects: dict[str, Json] = {}
#: `revisions` wie in immo.revisions, `conflicts`: je Kennung alle Stände mit laufender Nummer der Revision
buildings: dict[str, Json] = {}
#: `revisions`: alle Stände der Variante
variants: dict[str, Json] = {}
assets: dict[str, Json] = {}
shares: dict[str, Json] = {}
analyses: dict[str, Json] = {}
#: Nächste schreibende Antworten je Token erzwingen (Fehlerfälle): Listen aus (Status, Zusatz)
forced: dict[str, list[tuple[int, Json]]] = defaultdict(list)
computing: set[str] = set()
#: Idempotency-Key je Person: (Anfrage, ID des Angelegten)
created: dict[tuple[str, str], tuple[str, str]] = {}


@app.middleware("http")
async def _private(request: Request, call_next: Any) -> Response:
    response: Response = await call_next(request)
    response.headers.update(problems.privacy(request.url.path))
    return response


def now() -> str:
    return modeling.now()


def user(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme != "Bearer" or not token.startswith("stub."):
        raise Problem(401, "Gültiges Bearer-Token erforderlich", {"WWW-Authenticate": "Bearer"})
    if forced[token] and request.method != "GET":
        status, extra = forced[token].pop(0)
        raise Problem(status, headers={"Retry-After": "1"} if status in (429, 503) else None, **extra)
    return users.setdefault(token, str(uuid4()))


User = Annotated[str, Depends(user)]
EDIT = ("owner", "editor")


@contextmanager
def compute(uid: str) -> Iterator[None]:
    """Wie der Limiter: Eine zweite gleichzeitige Änderung derselben Person wird abgewiesen."""
    if uid in computing:
        raise Problem(429, "Es läuft bereits eine Berechnung", {"Retry-After": "1"})
    computing.add(uid)
    try:
        yield
    finally:
        computing.discard(uid)


def role(uid: str, org: str, *allowed: str) -> str:
    mine = members.get(org, {}).get(uid)
    if mine is None:
        raise not_found()
    if allowed and mine not in allowed:
        raise Problem(403, "Rolle hat dieses Recht nicht")
    return mine


def project(uid: str, id: Any, *allowed: str) -> Json:
    found = projects.get(str(id))
    if found is None:
        raise not_found()
    role(uid, found["organizationId"], *(allowed or EDIT))
    return found


def building(uid: str, id: Any, *allowed: str) -> Json:
    found = buildings.get(str(id))
    if found is None:
        raise not_found()
    project(uid, found["projectId"], *allowed)
    return found


def variant(uid: str, id: Any) -> Json:
    found = variants.get(str(id))
    if found is None:
        raise not_found()
    building(uid, found["buildingId"])
    return found


def earlier(uid: str, key: str | None, table: dict[str, Json], parent: UUID, body: Schema) -> str | None:
    """ID des mit diesem Schlüssel schon Angelegten."""
    if key is None or (uid, key) not in created:
        return None
    request, target = created[uid, key]
    if request != f"{parent}{body.model_dump_json()}":
        raise Problem(422, "Idempotency-Key gehört zu einer anderen Anfrage", code="idempotency_key_reused")
    if target not in table:
        raise Problem(409, "Das damit Angelegte wurde inzwischen gelöscht", code="idempotency_target_deleted")
    return target


def remember(uid: str, key: str | None, target: str, parent: UUID, body: Schema) -> None:
    if key is not None:
        created[uid, key] = (f"{parent}{body.model_dump_json()}", target)


def page(items: list[Json], limit: int, cursor: Any = None, key: str = "id") -> Json:
    """Nach Schlüssel geordnet wie in der Datenbank, nicht nach Anlage."""
    rest = sorted((i for i in items if cursor is None or i[key] > cursor), key=lambda i: i[key])
    return {"items": rest[:limit], "nextCursor": str(rest[limit - 1][key]) if len(rest) > limit else None}


Cursor = Annotated[str | None, Query()]


@app.post("/nur-entwicklung/token")
async def token(request: Request) -> Any:
    subject = (await request.json())["subject"]
    return {"accessToken": "stub." + base64.urlsafe_b64encode(subject.encode()).decode(), "expiresIn": 900}


@app.post("/test/force")
async def force(request: Request) -> Any:
    body = await request.json()
    token = request.headers["authorization"].removeprefix("Bearer ")
    forced[token].extend([(body["status"], body.get("extra", {}))] * body.get("times", 1))
    return {}


# --- Verwaltung ---

@app.get("/v1/me")
def me(uid: User) -> Any:
    return {"userId": uid, "organizations": [{**o, "role": members[i][uid]} for i, o in orgs.items() if uid in members[i]]}


@app.post("/v1/organizations", status_code=201)
def create_org(body: NameIn, uid: User) -> Any:
    id = str(uuid4())
    orgs[id] = {"id": id, "name": body.name}
    members[id][uid] = "owner"
    return {**orgs[id], "role": "owner"}


@app.get("/v1/organizations/{id}")
def get_org(id: UUID, uid: User) -> Any:
    mine = role(uid, str(id))
    return {**orgs[str(id)], "role": mine}


@app.delete("/v1/organizations/{id}", status_code=204)
def delete_org(id: UUID, uid: User) -> Response:
    role(uid, str(id), "owner")
    del orgs[str(id)], members[str(id)]
    return gone(sum(drop_project(p) for p in [p for p, x in projects.items() if x["organizationId"] == str(id)]))


@app.get("/v1/organizations/{id}/export")
def export(id: UUID, uid: User) -> Response:
    role(uid, str(id), "owner")
    return Response(b"PK\x05\x06" + b"\0" * 18, media_type="application/zip")


@app.get("/v1/organizations/{id}/members")
def list_members(id: UUID, uid: User, limit: Limit = 50, cursor: Cursor = None) -> Any:
    role(uid, str(id), "owner")
    return page([{"userId": u, "role": r} for u, r in members[str(id)].items()], limit, cursor, "userId")


def keep_owner(org: str, member: str) -> None:
    if not any(r == "owner" for u, r in members[org].items() if u != member):
        raise Problem(409, "Die Organisation braucht mindestens einen Owner")


@app.put("/v1/organizations/{id}/members/{member}")
def put_member(id: UUID, member: UUID, body: RoleIn, uid: User) -> Any:
    role(uid, str(id), "owner")
    if body.role != "owner":
        keep_owner(str(id), str(member))
    if str(member) not in users.values():
        raise not_found()
    members[str(id)][str(member)] = body.role
    if body.role == "viewer":
        end_shares(lambda s: s["out"]["createdBy"] == str(member) and projects[s["out"]["projectId"]]["organizationId"] == str(id))
    return {"userId": str(member), "role": body.role}


@app.delete("/v1/organizations/{id}/members/{member}", status_code=204)
def delete_member(id: UUID, member: UUID, uid: User) -> Response:
    role(uid, str(id), "owner")
    keep_owner(str(id), str(member))
    if members[str(id)].pop(str(member), None) is None:
        raise not_found()
    end_shares(lambda s: s["out"]["createdBy"] == str(member) and projects[s["out"]["projectId"]]["organizationId"] == str(id))
    return Response(status_code=204)


@app.post("/v1/organizations/{id}/projects", status_code=201)
def create_project(id: UUID, body: NameIn, uid: User, key: IdempotencyKey = None) -> Any:
    role(uid, str(id), *EDIT)
    if known := earlier(uid, key, projects, id, body):
        return projects[known]
    pid = str(uuid4())
    projects[pid] = {"id": pid, "organizationId": str(id), "name": body.name}
    remember(uid, key, pid, id, body)
    return projects[pid]


@app.get("/v1/organizations/{id}/projects")
def list_projects(id: UUID, uid: User, limit: Limit = 50, cursor: Cursor = None) -> Any:
    role(uid, str(id), *EDIT)
    return page([p for p in projects.values() if p["organizationId"] == str(id)], limit, cursor)


@app.get("/v1/projects/{id}")
def get_project(id: UUID, uid: User) -> Any:
    return project(uid, id)


@app.patch("/v1/projects/{id}")
def rename_project(id: UUID, body: NameIn, uid: User) -> Any:
    project(uid, id)["name"] = body.name
    return projects[str(id)]


def gone(ended: int) -> Response:
    return Response(status_code=204, headers={"X-Ended-Shares": str(ended)})


def end_shares(affected: Callable[[Json], bool]) -> int:
    ended = [k for k, s in shares.items() if affected(s)]
    for sid in ended:
        del shares[sid]
    return len(ended)


def drop_project(id: str) -> int:
    ended = end_shares(lambda s: s["out"]["projectId"] == id)
    projects.pop(id)
    for a in [a for a, x in assets.items() if x["out"]["projectId"] == id]:
        drop_asset(a)
    for b in [b for b, x in buildings.items() if x["projectId"] == id]:
        drop_building(b)
    return ended


def drop_building(id: str) -> None:
    del buildings[id]
    for v in [v for v, x in variants.items() if x["buildingId"] == id]:
        del variants[v]


@app.delete("/v1/projects/{id}", status_code=204)
def delete_project(id: UUID, uid: User) -> Response:
    project(uid, id, "owner")
    return gone(drop_project(str(id)))


# --- Gebäude ---

def head(b: Json) -> Json:
    result: Json = b["revisions"][-1]
    return result


def summary(b: Json) -> Json:
    return {k: b[k] for k in ("id", "projectId", "name")} | {"revision": head(b)["id"]}


def full(b: Json) -> Json:
    return summary(b) | {"model": json.loads(head(b)["document"])["snapshot"]}


def store(b: Json, uid: str, result: Json) -> None:
    seq = len(b["revisions"])
    b["revisions"].append({"seq": seq, "createdBy": uid, **{k: result[k] for k in ("id", "parentId", "document")}})
    for c in result["conflicts"]:
        b["conflicts"][c["id"]].append((seq, c))


def current(b: Json, base: str) -> str:
    if base != head(b)["id"]:
        raise Problem(409, "Veraltete Basisrevision", currentRevision=head(b)["id"])
    document: str = head(b)["document"]
    return document


def latest(b: Json, until: int | None = None, since: int = -1) -> list[Json]:
    """Letzte Stände der Konflikte bis zur Revision `until`; nur solche, die sich nach `since` geändert haben."""
    states = [[c for seq, c in all_states if until is None or seq <= until]
              for all_states in b["conflicts"].values() if all_states[-1][0] > since]
    return [s[-1] for s in states if s]


@app.post("/v1/projects/{id}/buildings", status_code=201)
def create_building(id: UUID, body: NameIn, uid: User, key: IdempotencyKey = None) -> Any:
    project(uid, id)
    if known := earlier(uid, key, buildings, id, body):
        return full(buildings[known])
    bid = str(uuid4())
    buildings[bid] = {"id": bid, "projectId": str(id), "name": body.name, "revisions": [], "conflicts": defaultdict(list),
                      "hints": []}
    store(buildings[bid], uid, modeling.create(bid, body.name))
    remember(uid, key, bid, id, body)
    return full(buildings[bid])


@app.get("/v1/projects/{id}/buildings")
def list_buildings(id: UUID, uid: User, limit: Limit = 50, cursor: Cursor = None) -> Any:
    project(uid, id)
    return page([summary(b) for b in buildings.values() if b["projectId"] == str(id)], limit, cursor)


@app.get("/v1/buildings/{id}")
def get_building(id: UUID, uid: User) -> Any:
    return full(building(uid, id))


@app.delete("/v1/buildings/{id}", status_code=204)
def delete_building(id: UUID, uid: User) -> Response:
    building(uid, id, "owner")
    ended = end_shares(lambda s: str(id) in s["buildings"])
    drop_building(str(id))
    return gone(ended)


@app.get("/v1/buildings/{id}/revisions")
def list_revisions(id: UUID, uid: User, limit: Limit = 50, cursor: int = -1) -> Any:
    return page([{k: r[k] for k in ("seq", "id", "parentId", "createdBy")} for r in building(uid, id)["revisions"]],
                limit, cursor, "seq")


def find_revision(b: Json, revision: str | None) -> Json:
    found = next((r for r in b["revisions"] if r["id"] == revision), None)
    if found is None:
        raise not_found()
    return found


@app.get("/v1/buildings/{id}/revisions/{revision}")
def get_revision(id: UUID, revision: str, uid: User) -> Any:
    r = find_revision(building(uid, id), revision)
    return {"id": r["id"], "parentId": r["parentId"], "model": json.loads(r["document"])["snapshot"]}


@app.post("/v1/buildings/{id}/operations", status_code=201)
def operate(id: UUID, body: OperationsIn, uid: User) -> Any:
    owner = any(o.get("op") == "DeleteSource" for o in body.operations)
    b = building(uid, id, *(("owner",) if owner else ()))
    document = current(b, body.base_revision)
    named = {str(o["conflictId"]) for o in body.operations if o.get("conflictId")}
    calibrates = any(o.get("op") == "CalibrateScale" for o in body.operations)
    every = calibrates or any(o.get("op") in ("DeleteLevel", "SplitWall") for o in body.operations)
    if calibrates and len(body.operations) > 1:
        raise Problem(422, "CalibrateScale muss die einzige Operation einer Anfrage sein")
    with compute(uid):
        result = modeling.apply(
            document, body.operations, uid, [c["document"] for c in latest(b) if every or c["id"] in named],
            [i for i in named if any(c["resolution"] == "take_proposed" for _, c in b["conflicts"].get(i, ()))])
    store(b, uid, result)
    if result["sourceGone"]:
        end_shares(lambda s: str(id) in s["buildings"])
    hint(b, result["hints"])
    return full(b) | {"uncheckedDeletions": result["uncheckedDeletions"]}


def hint(b: Json, found: Json | None) -> None:
    """Ersetzt die Hinweise dieser Etage zu diesem Massstabsstand; andere Stände bleiben für Undo."""
    if found is None:
        return
    level = {k: found[k] for k in ("levelId", "scaleStamp")}
    b["hints"] = [h for h in b["hints"] if any(h[k] != v for k, v in level.items())]
    b["hints"] += [{**level, "id": str(uuid4()), "deletionId": d["deletionId"], "elementType": d["elementType"],
                    "deletedLevelId": d["levelId"], "candidates": d["candidates"], "createdAt": now()} for d in found["items"]]


@app.get("/v1/buildings/{id}/hints")
def list_hints(id: UUID, uid: User, limit: Limit = 50, cursor: Cursor = None) -> Any:
    b = building(uid, id)
    levels = json.loads(head(b)["document"])["snapshot"]["levels"]
    stamps = {level["id"]: level["scaleStamp"] for level in levels}
    there = {e["id"] for level in levels for part in level.values() if isinstance(part, list) for e in part}
    return page([{**{k: v for k, v in h.items() if k != "scaleStamp"}, "candidates": [c for c in h["candidates"] if c in there]}
                 for h in b["hints"] if stamps.get(h["levelId"]) == h["scaleStamp"]], limit, cursor)


@app.delete("/v1/buildings/{id}/hints/{hint_id}", status_code=204)
def dismiss_hint(id: UUID, hint_id: UUID, uid: User) -> Response:
    b = building(uid, id)
    left = [h for h in b["hints"] if h["id"] != str(hint_id)]
    if len(left) == len(b["hints"]):
        raise not_found()
    b["hints"] = left
    return Response(status_code=204)


def restore(uid: str, id: UUID, base: str, revision: str | None) -> Json:
    b = building(uid, id)
    document = current(b, base)
    if revision is None and (revision := head(b)["parentId"]) is None:
        raise Problem(422, "Nichts rückgängig zu machen")
    target = find_revision(b, revision)
    then, today = (latest(b, target["seq"], target["seq"]), latest(b, None, target["seq"]))
    with compute(uid):
        store(b, uid, modeling.restore_revision(document, target["document"], [c["document"] for c in then],
                                                [c["document"] for c in today], uid))
    return full(b)


@app.post("/v1/buildings/{id}/undo", status_code=201)
def undo(id: UUID, body: UndoIn, uid: User) -> Any:
    return restore(uid, id, body.base_revision, None)


@app.post("/v1/buildings/{id}/restore", status_code=201)
def restore_revision(id: UUID, body: RestoreIn, uid: User) -> Any:
    return restore(uid, id, body.base_revision, body.revision_id)


@app.get("/v1/buildings/{id}/conflicts")
def conflicts(id: UUID, uid: User, status: Literal["open", "resolved"] | None = None, limit: Limit = 50,
              cursor: Cursor = None) -> Any:
    return page([{"id": c["id"], "status": c["status"], "conflict": json.loads(c["document"])}
                 for c in latest(building(uid, id)) if status in (None, c["status"])], limit, cursor)


@app.post("/test/buildings/{id}/returned")
def make_returned(id: str) -> Any:
    """Eine Etage ohne Massstab aus einem Teilplan: eine Wand mit Tür zwischen (4200, 4350) und (5800, 4350), auf 40 %."""
    b = buildings[id]
    before = Revision.model_validate_json(head(b)["document"])
    meta = {"provenance": {"method": "floorplan_extraction", "createdAt": now()}, "confidence": 0.7}

    def element(type: str, id: str, plain: Json, **sourced: Any) -> Json:
        return {"type": type, "id": id, "existence": meta, **plain, **{k: {"value": v, **meta} for k, v in sourced.items()}}

    parts = [
        element("level", "L9", {}, index=1, elevation=2800, defaultHeight=2500, scaleStatus="uncalibrated", completeness="partial"),
        element("node", "na", {}, position={"x": 1680, "y": 1740}), element("node", "nb", {}, position={"x": 2320, "y": 1740}),
        element("wall", "neu", {"startNode": "na", "endNode": "nb"}, thickness=40, height=2500, alignment="center", kind="interior"),
        element("opening", "tuer", {"hostWall": "neu", "hinge": None}, kind="door", offset=200, width=300, height=2000, sillHeight=0)]
    after, done = accept_proposal(History(revisions=(before,)), Proposal.model_validate_json(json.dumps({
        "id": "p2", "baseRevision": before.id, "author": "pipeline", "scale": "uncalibrated",
        "operations": [{"op": "AddElement", "author": "pipeline", "baseRevision": before.id, "at": now(),
                        "levelId": None if p["type"] == "level" else "L9", "element": p} for p in parts]})),
        user_id="u", base_revision=before.id)
    store(b, "u", modeling.revision_result(after.head, before))
    hint(b, modeling.hints(after.head, "L9", unchecked_deletions(after, done)))
    return {}


@app.post("/test/buildings/{id}/conflict")
def make_conflict(id: str) -> Any:
    """Eine automatische Erkennung schlägt für die erste Wand eine andere Dicke vor."""
    b = buildings[id]
    before = Revision.model_validate_json(head(b)["document"])
    wall = before.snapshot.levels[0].walls[0]
    meta = Meta(provenance=Provenance(method="floorplan_extraction", created_at=now()), confidence=0.7)
    who: Any = {"author": "pipeline", "base_revision": before.id, "at": now()}
    ops = (SetAttribute(element_id=wall.id, field="thickness", value=wall.thickness.value + 65, meta=meta, **who),)
    after, _ = accept_proposal(History(revisions=(before,)), Proposal(
        id="p1", base_revision=before.id, author="pipeline", operations=ops, scale="calibrated"),
        user_id="u", base_revision=before.id)
    store(b, "u", modeling.revision_result(after.head, before))
    return {}


# --- Dateien ---

@app.post("/v1/projects/{id}/assets", status_code=201)
def create_asset(id: UUID, body: AssetIn, uid: User, key: IdempotencyKey = None) -> Any:
    project(uid, id)
    if not (aid := earlier(uid, key, assets, id, body)):
        aid = str(uuid4())
        out = Asset(id=UUID(aid), project_id=id, status="pending", reason=None, info=None,
                    created_at=datetime.now(UTC), **body.model_dump()).model_dump(mode="json", by_alias=True)
        assets[aid] = {"out": out, "data": None}
        remember(uid, key, aid, id, body)
    return {"asset": assets[aid]["out"], "uploadUrl": f"/v1/uploads/x/{aid}?signature=1",
            "expiresAt": (datetime.now(UTC) + timedelta(minutes=5)).isoformat()}


@app.put("/v1/uploads/x/{id}", status_code=204)
async def upload(id: str, request: Request) -> Response:
    entry, data = assets[id], await request.body()
    if request.headers.get("content-type") != entry["out"]["contentType"]:
        raise Problem(415, "Content-Type weicht vom Auftrag ab")
    if len(data) != entry["out"]["size"] or hashlib.sha256(data).hexdigest() != entry["out"]["sha256"]:
        raise Problem(422, "Größe oder Prüfsumme stimmt nicht")
    entry["data"] = data
    return Response(status_code=204)


def asset(uid: str, id: Any, *allowed: str) -> Json:
    found = assets.get(str(id))
    if found is None:
        raise not_found()
    project(uid, found["out"]["projectId"], *allowed)
    return found


@app.post("/v1/assets/{id}/complete")
def complete(id: UUID, uid: User) -> Any:
    """Nur PNG, ohne Sandbox und ohne verkleinerte Vorschau."""
    entry = asset(uid, id)
    out, data = entry["out"], entry["data"]
    if out["status"] == "ready":
        return out
    if data is None:
        raise Problem(409, "Datei wurde noch nicht hochgeladen")
    if data[:4] != b"\x89PNG":
        out |= {"status": "rejected", "reason": "Datei abgewiesen: Inhalt passt nicht zum Dateityp"}
    if out["status"] == "rejected":
        raise Problem(422, out["reason"])
    width, height = struct.unpack(">II", data[16:24])
    out |= {"status": "ready", "info": {"width": width, "height": height, "unit": "px", "orientation": 1, "pages": 1,
                                        "previewWidth": width, "previewHeight": height}}
    return out


@app.get("/v1/projects/{id}/assets")
def list_assets(id: UUID, uid: User, limit: Limit = 50, cursor: Cursor = None) -> Any:
    project(uid, id)
    return page([a["out"] for a in assets.values() if a["out"]["projectId"] == str(id)], limit, cursor)


@app.get("/v1/assets/{id}")
def get_asset(id: UUID, uid: User) -> Any:
    return asset(uid, id)["out"]


def deliver(entry: Json) -> Response:
    if entry["out"]["status"] != "ready":
        raise Problem(409, "Datei ist nicht geprüft")
    return Response(entry["data"], media_type="image/png", headers=FILE_HEADERS)


@app.get("/v1/assets/{id}/preview")
def preview(id: UUID, uid: User) -> Response:
    return deliver(asset(uid, id))


@app.get("/v1/assets/{id}/original")
def original(id: UUID, uid: User) -> Response:
    return deliver(asset(uid, id, "owner"))


@app.delete("/v1/assets/{id}", status_code=204)
def delete_asset(id: UUID, uid: User) -> Response:
    pid = asset(uid, id, "owner")["out"]["projectId"]
    drop_asset(str(id))
    return gone(end_shares(lambda s: s["out"]["projectId"] == pid))


def drop_asset(id: str) -> None:
    del assets[id]
    for a in [a for a, x in analyses.items() if x["assetId"] == id]:
        del analyses[a]


# --- Grundriss erkennen ---

@app.get("/v1/features")
def features(uid: User) -> Any:
    return {"floorplanProposals": os.environ.get("STUB_PROPOSALS", "1") == "1"}


@app.get("/test/plan.png")
def sample_plan(style: str = "moebliert", seed: int = 5000) -> Response:
    """Erfundener Plan aus dem Generator der Bewertung."""
    if str(FLOORPLAN / "bench") not in sys.path:
        sys.path.append(str(FLOORPLAN / "bench"))
    from synth import make_sample, style_of

    return Response(make_sample(seed, style_of(style, seed), "raster").data, media_type="image/png")


def analysis_out(a: Json) -> Json:
    fields = {k: a[k] for k in ("id", "assetId", "status", "method", "reason", "createdAt", "finishedAt")}
    result = _display(a["document"]).model_dump(mode="json", by_alias=True) if a["document"] else None
    return fields | {"result": result, "appliedLevelIds": a["applied"]}


def analysis(uid: str, id: Any) -> Json:
    found = analyses.get(str(id))
    if found is None:
        raise not_found()
    asset(uid, found["assetId"])
    return found


@app.post("/v1/assets/{id}/analyses", status_code=202)
def analyze(id: UUID, uid: User) -> Any:
    source = asset(uid, id)
    for a in analyses.values():
        if a["assetId"] == str(id) and a["status"] != "failed":
            return analysis_out(a)
    if source["out"]["kind"] != "floorplan":
        raise Problem(422, "Nur Grundrisse werden ausgewertet")
    if source["out"]["status"] != "ready":
        raise Problem(409, "Datei ist nicht geprüft")
    # eine gescheiterte startet unter derselben Kennung neu
    known = next((a["id"] for a in analyses.values() if a["assetId"] == str(id)), str(uuid4()))
    entry = analyses[known] = {"id": known, "assetId": str(id), "status": "queued", "method": "testserver", "reason": None,
                               "document": None, "applied": [], "createdAt": now(), "finishedAt": None}

    def run() -> None:
        time.sleep(float(os.environ.get("STUB_QUEUE_S", "0.8")))
        entry["status"] = "running"
        try:
            found = analyze_image(source["data"])
            time.sleep(0.8)
            entry.update(document=found.model_dump_json(), status="done")
        except PlanRejected as e:
            entry.update(status="failed", reason=str(e))
        entry["finishedAt"] = now()

    threading.Thread(target=run, daemon=True).start()
    return analysis_out(entry)


@app.get("/v1/assets/{id}/analyses")
def list_analyses(id: UUID, uid: User, limit: Limit = 50, cursor: Cursor = None) -> Any:
    asset(uid, id)
    return page([analysis_out(a) for a in analyses.values() if a["assetId"] == str(id)], limit, cursor)


@app.get("/v1/analyses/{id}")
def get_analysis(id: UUID, uid: User) -> Any:
    return analysis_out(analysis(uid, id))


@app.delete("/v1/analyses/{id}", status_code=204)
def delete_analysis(id: UUID, uid: User) -> Response:
    analysis(uid, id)
    del analyses[str(id)]
    return Response(status_code=204)


class Include(Schema):
    openings: bool = True
    rooms: bool = True


class ApplyIn(UndoIn):
    building_id: UUID
    include: Include = Include()


@app.post("/v1/analyses/{id}/apply", status_code=201)
def apply_analysis(id: UUID, body: ApplyIn, uid: User) -> Any:
    entry, b = analysis(uid, id), building(uid, body.building_id)
    if b["projectId"] != assets[entry["assetId"]]["out"]["projectId"]:
        raise not_found()
    if entry["status"] != "done":
        raise Problem(409, "Analyse ist nicht fertig")
    document, level_id = current(b, body.base_revision), f"lvl_{uuid4().hex}"
    found = Analysis.model_validate_json(entry["document"])
    with compute(uid):
        done = proposing.accept(document, found.model_dump_json(), [c["document"] for c in latest(b)], uid, str(id),
                                entry["assetId"], level_id, body.include.model_dump())
    for result in done["revisions"]:
        store(b, uid, result)
    hint(b, done["revisions"][-1]["hints"])
    entry["applied"] = [level_id, *entry["applied"]]
    return {"building": full(b), "levelId": level_id, "appliedLevelIds": entry["applied"],
            "conflictIds": done["conflictIds"], "rejected": done["rejected"],
            "uncheckedDeletions": done["uncheckedDeletions"]}


# --- Einrichtung ---

@app.get("/v1/catalog")
def get_catalog(uid: User) -> Any:
    return interior.dump(interior.catalog())


def newest(v: Json) -> Json:
    result: Json = v["revisions"][-1]
    return result


def variant_summary(v: Json) -> Json:
    return {k: newest(v)["variant"][k] for k in ("id", "name", "buildingId", "revision", "buildingRevisionId")}


def text(v: Json) -> str:
    return json.dumps(v)


def append(v: Json, uid: str, state: Json, author: str = "user", restored_from: int | None = None) -> Json:
    state["variant"]["name"] = v["name"]  # gehört nicht zum Verlauf
    v["revisions"].append({"variant": state["variant"], "author": author, "restoredFrom": restored_from,
                           "createdBy": uid, "createdAt": now()})
    return state


def new_variant(uid: str, value: Json) -> Json:
    variants[value["id"]] = {"buildingId": value["buildingId"], "name": value["name"], "revisions": []}
    append(variants[value["id"]], uid, {"variant": value})
    return value


@app.post("/v1/buildings/{id}/variants", status_code=201)
def create_variant(id: UUID, body: NameIn, uid: User, key: IdempotencyKey = None) -> Any:
    b = building(uid, id)
    if known := earlier(uid, key, variants, id, body):
        return newest(variants[known])["variant"]
    made = new_variant(uid, designing.create(str(uuid4()), body.name, head(b)["document"]))
    remember(uid, key, made["id"], id, body)
    return made


@app.get("/v1/buildings/{id}/variants")
def list_variants(id: UUID, uid: User, limit: Limit = 50, cursor: Cursor = None) -> Any:
    building(uid, id)
    return page([variant_summary(v) for v in variants.values() if v["buildingId"] == str(id)], limit, cursor)


@app.post("/v1/variants/{id}/duplicate", status_code=201)
def duplicate(id: UUID, body: NameIn, uid: User) -> Any:
    return new_variant(uid, designing.duplicate(text(newest(variant(uid, id))["variant"]), str(uuid4()), body.name))


def documents(v: Json) -> tuple[str, str]:
    return text(newest(v)["variant"]), head(buildings[v["buildingId"]])["document"]


@app.get("/v1/variants/{id}")
def get_variant(id: UUID, uid: User) -> Any:
    return designing.view(*documents(variant(uid, id)))


@app.get("/v1/variants/{id}/check")
def check_variant(id: UUID, uid: User) -> Any:
    return get_variant(id, uid)["report"]


@app.patch("/v1/variants/{id}")
def rename_variant(id: UUID, body: NameIn, uid: User) -> Any:
    v = variant(uid, id)
    v["name"] = newest(v)["variant"]["name"] = body.name
    return variant_summary(v)


@app.delete("/v1/variants/{id}", status_code=204)
def delete_variant(id: UUID, uid: User) -> Response:
    variant(uid, id)
    del variants[str(id)]
    return gone(end_shares(lambda s: str(id) in s["variants"]))


def writable(v: Json, base: int) -> None:
    if base != newest(v)["variant"]["revision"]:
        raise Problem(409, "Veraltete Basisrevision", currentRevision=newest(v)["variant"]["revision"])


@app.post("/v1/variants/{id}/operations")
def furnish_variant(id: UUID, body: DesignOperationsIn, uid: User) -> Any:
    v = variant(uid, id)
    writable(v, body.base_revision)
    with compute(uid):
        state = designing.operate(*documents(v), body.operations, body.assistant_proposal)
    return append(v, uid, state, "assistant" if body.assistant_proposal else "user")


@app.get("/v1/variants/{id}/revisions")
def list_variant_revisions(id: UUID, uid: User, limit: Limit = 50, cursor: int = -1) -> Any:
    rows = [{"revision": r["variant"]["revision"], "buildingRevisionId": r["variant"]["buildingRevisionId"],
             **{k: r[k] for k in ("author", "restoredFrom", "createdBy", "createdAt")}} for r in variant(uid, id)["revisions"]]
    return page(rows, limit, cursor, "revision")


class VariantUndoIn(Schema):
    base_revision: Annotated[int, Field(ge=0)]


class VariantRestoreIn(VariantUndoIn):
    revision: Annotated[int, Field(ge=0)]


def restore_variant(uid: str, id: UUID, base: int, wanted: int, missing: Problem) -> Json:
    v = variant(uid, id)
    writable(v, base)
    found = next((r["variant"] for r in v["revisions"] if r["variant"]["revision"] == wanted), None)
    if found is None:
        raise missing
    return append(v, uid, designing.view(text(found | {"revision": base + 1}), documents(v)[1]), restored_from=wanted)


@app.post("/v1/variants/{id}/undo")
def undo_variant(id: UUID, body: VariantUndoIn, uid: User) -> Any:
    return restore_variant(uid, id, body.base_revision, body.base_revision - 1, Problem(422, "Nichts rückgängig zu machen"))


@app.post("/v1/variants/{id}/restore")
def restore_variant_revision(id: UUID, body: VariantRestoreIn, uid: User) -> Any:
    return restore_variant(uid, id, body.base_revision, body.revision, not_found())


@app.post("/v1/variants/{id}/suggest")
def suggest_design(id: UUID, body: SuggestIn, uid: User) -> Any:
    v = variant(uid, id)
    with compute(uid):
        return designing.suggest(*documents(v), body.space_id, body.wishes)


# --- Export und Freigaben ---

def render(kind: Any, b: Json, level_id: str | None = None, variant_id: Any = None, title: str | None = None) -> bytes:
    design = None
    if variant_id is not None:
        v = variants.get(str(variant_id))
        if v is None or v["buildingId"] != b["id"]:
            raise not_found()
        design = text(newest(v)["variant"])
    return base64.b64decode(designing.render(kind, head(b)["document"], level_id, design, title))


def file(kind: str, data: bytes) -> Response:
    return Response(data, media_type=MEDIA[kind], headers={
        **FILE_HEADERS, "Content-Disposition": f"attachment; filename=export.{kind[-3:]}"})


@app.get("/v1/buildings/{id}/levels/{level_id}/plan.{kind}")
def plan(id: UUID, level_id: str, kind: Literal["svg", "pdf"], uid: User) -> Response:
    return file(f"plan_{kind}", render(f"plan_{kind}", building(uid, id), level_id))


@app.get("/v1/buildings/{id}/model.glb")
def model_glb(id: UUID, uid: User, variant: UUID | None = None) -> Response:
    return file("model_glb", render("model_glb", building(uid, id), None, variant))


@app.post("/v1/projects/{id}/shares", status_code=201)
def create_share(id: UUID, body: ShareIn, uid: User, key: IdempotencyKey = None) -> Any:
    project(uid, id)
    if not datetime.now(UTC) < body.expires_at <= datetime.now(UTC) + timedelta(days=30):
        raise Problem(422, "Ablauf muss in den nächsten 30 Tagen liegen")
    if known := earlier(uid, key, shares, id, body):
        raise Problem(409, "Freigabe besteht schon", code="share_already_created", shareId=known)
    secret, sid, items, data, number = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("="), str(uuid4()), [], {}, defaultdict(int)
    for item in body.items:
        b = building(uid, item.building_id)
        if b["projectId"] != str(id):
            raise not_found()
        number[item.kind] += 1
        title = item.title or f"{'Grundriss' if item.kind == 'plan_svg' else '3D-Modell'} {number[item.kind]}"
        items.append({"id": str(uuid4()), "kind": item.kind, "title": title})
        data[items[-1]["id"]] = (item.kind, render(item.kind, b, item.level_id, item.variant_id, title))
    out = Share.model_validate({"id": sid, "projectId": id, "name": body.name, "expiresAt": body.expires_at,
                                "createdAt": datetime.now(UTC), "createdBy": uid, "items": items}, strict=False)
    shares[sid] = {"token": secret, "out": out.model_dump(mode="json", by_alias=True), "data": data,
                   "buildings": {str(i.building_id) for i in body.items}, "variants": {str(i.variant_id) for i in body.items}}
    remember(uid, key, sid, id, body)
    return {"share": shares[sid]["out"], "token": secret}


@app.get("/v1/projects/{id}/shares")
def list_shares(id: UUID, uid: User, limit: Limit = 50, cursor: Cursor = None) -> Any:
    project(uid, id)
    return page([s["out"] for s in shares.values() if s["out"]["projectId"] == str(id)], limit, cursor)


@app.delete("/v1/shares/{id}", status_code=204)
def delete_share(id: UUID, uid: User) -> Response:
    if str(id) not in shares:
        raise not_found()
    project(uid, shares[str(id)]["out"]["projectId"])
    del shares[str(id)]
    return Response(status_code=204)


def shared(request: Request) -> Json:
    secret = request.headers.get("x-share-token")
    found = next((s for s in shares.values() if s["token"] == secret
                  and datetime.fromisoformat(s["out"]["expiresAt"]) > datetime.now(UTC)), None)
    if found is None:
        raise Problem(404, "Freigabe nicht verfügbar")
    return found


@app.get("/v1/shared")
def get_shared(request: Request) -> SharedView:
    out = shared(request)["out"]
    return SharedView(name=out["name"], expires_at=out["expiresAt"], items=out["items"])


@app.get("/v1/shared/objects/{id}")
def get_shared_object(id: UUID, request: Request) -> Response:
    item = shared(request)["data"].get(str(id))
    if item is None:
        raise Problem(404, "Freigabe nicht verfügbar")
    return Response(item[1], media_type=MEDIA[item[0]], headers={**FILE_HEADERS, "Content-Disposition": "inline"})


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8100")), log_level="warning")
