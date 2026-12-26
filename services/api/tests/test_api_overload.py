"""Überlast und Abbruch: Befunde M-1 und N-1 bis N-6 der Security-Prüfung vom 2026-12-25."""

from __future__ import annotations

import asyncio
import re
import threading
import time
from collections.abc import AsyncIterator
from contextlib import ExitStack
from typing import Any
from uuid import UUID, uuid4

import pytest
from apisupport import Env, add_level, announce, objects, picture, send, share_body, with_room
from immo_api import limits, modeling, worker
from immo_api.main import _refuse_open_proxy
from immo_api.storage import FileStore
from test_api_limits import limited


def _uploaded(env: Env, t: Any) -> str:
    created = announce(env, t.users["owner"], t.project, picture()).json()
    assert send(env, created["uploadUrl"], picture()).status_code == 204
    return str(created["asset"]["id"])


def test_files_are_loaded_only_with_a_slot_and_queue_is_bounded(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()
    assets = [_uploaded(env, t) for _ in range(3)]
    release, reads = threading.Event(), []
    original_read, original_inspect = FileStore.read, worker.inspect_file

    async def read(store: FileStore, key: str) -> Any:
        reads.append(key)
        return await original_read(store, key)

    async def inspect(*args: Any) -> Any:
        while not release.is_set():
            await asyncio.sleep(0.01)
        return await original_inspect(*args)

    monkeypatch.setattr(FileStore, "read", read)
    monkeypatch.setattr(limits, "inspect_file", inspect)
    with limited(env, file_workers=1, max_waiting=1) as small:
        codes: list[int] = []
        threads = [threading.Thread(target=lambda a=asset: codes.append(small.call(
            t.users["owner"], "POST", f"/v1/assets/{a}/complete").status_code)) for asset in assets[:2]]
        for thread in threads:
            thread.start()
        while not small.app.state.limiter._file_slots._waiting or not reads:
            time.sleep(0.01)
        refused = small.call(t.users["owner"], "POST", f"/v1/assets/{assets[2]}/complete")
        assert refused.status_code == 503 and refused.headers["retry-after"]
        assert len(reads) == 1  # der Wartende hat nichts geladen
        release.set()
        for thread in threads:
            thread.join(30)
        assert codes == [200, 200]
        # die Abweisung wegen Überlast ist nicht endgültig
        assert small.call(t.users["owner"], "POST", f"/v1/assets/{assets[2]}/complete").status_code == 200


def test_endless_output_of_inspection_is_cut_off(env: Env, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    script = tmp_path / "endlos.py"
    script.write_text("import sys\nsys.stdin.buffer.read()\nwhile True: sys.stdout.buffer.write(b'x' * 65536)\n")
    monkeypatch.setattr(worker, "SANDBOX", script)
    t = env.tenant()
    asset = _uploaded(env, t)
    started = time.monotonic()
    assert env.call(t.users["owner"], "POST", f"/v1/assets/{asset}/complete").status_code == 422
    assert time.monotonic() - started < 10 and objects(env, t.org) == []  # vor dem Zeitlimit von 20 s


def test_oversized_answer_of_model_process_is_refused(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()
    path = f"/v1/buildings/{t.building}/operations"
    body = {"baseRevision": t.revision, "operations": [add_level()]}
    monkeypatch.setattr(worker, "MAX_ANSWER_BYTES", 100)
    assert env.call(t.users["owner"], "POST", path, json=body).status_code == 503
    monkeypatch.undo()
    assert env.call(t.users["owner"], "POST", path, json=body).status_code == 201


@pytest.mark.parametrize("path", ["/v1/assets/00000000-0000-0000-0000-000000000000/complete", "/v1/me",
                                  "/v1/uploads/x/y/z", "/v1/shared"])
def test_slow_body_without_login_gets_only_the_short_budget(env: Env, path: str) -> None:
    sent: list[Any] = []

    async def receive() -> Any:
        await asyncio.sleep(0.05)
        return {"type": "http.request", "body": b"x", "more_body": True}

    async def send_(message: Any) -> None:
        sent.append(message)

    async def run(app: Any) -> None:
        await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "path": path,
                   "raw_path": path.encode(), "query_string": b"", "headers": [], "scheme": "http",
                   "server": ("test", 80), "client": ("1.2.3.4", 1), "root_path": ""}, receive, send_)

    with limited(env, request_timeout_s=0.5) as small:
        assert small.client.portal is not None
        started = time.monotonic()
        small.client.portal.call(run, small.app)
        assert time.monotonic() - started < 3 and sent[0]["status"] == 503


def test_parallel_uploads_are_capped(env: Env) -> None:
    a, b = env.tenant(), env.tenant()
    limiter, settings = env.app.state.limiter, env.settings
    urls = [announce(env, t.users["owner"], t.project, picture()).json()["uploadUrl"] for t in (a, b)]
    for _ in range(settings.uploads_per_organization):
        limiter._active[("uploads", UUID(a.org))] = limiter._active.get(("uploads", UUID(a.org)), 0) + 1
    assert send(env, urls[0], picture()).status_code == 429
    assert send(env, urls[1], picture()).status_code == 204
    del limiter._active[("uploads", UUID(a.org))]
    limiter._active["uploads"] = settings.max_uploads
    assert send(env, urls[0], picture()).status_code == 429
    del limiter._active["uploads"]
    user = UUID(a.ids["owner"])  # S-2: über alle Organisationen hinweg
    with ExitStack() as held:
        for _ in range(settings.uploads_per_user):
            held.enter_context(limiter.capped(("uploads", user), 99))
        assert send(env, urls[0], picture()).status_code == 429
    assert send(env, re.sub(r"user=[^&]+", f"user={b.ids['owner']}", urls[0]), picture()).status_code == 403
    assert send(env, urls[0], picture()).status_code == 204
    assert not [key for key in limiter._active if "uploads" in str(key)]


def test_deletion_during_inspection_leaves_no_objects(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()
    asset = _uploaded(env, t)
    original = worker.inspect_file

    async def inspect(*args: Any) -> Any:
        result = await original(*args)
        await asyncio.to_thread(env.ok, t.users["owner"], "DELETE", f"/v1/assets/{asset}")
        return result

    monkeypatch.setattr(limits, "inspect_file", inspect)
    assert env.call(t.users["owner"], "POST", f"/v1/assets/{asset}/complete").status_code == 404
    assert objects(env, t.org) == []


def test_large_deletion_has_its_own_budget(env: Env) -> None:
    t = env.tenant()
    env.db.fetch("CREATE FUNCTION public.langsam() RETURNS trigger LANGUAGE plpgsql AS "
                 "$$ BEGIN PERFORM pg_sleep(1.5); RETURN old; END $$")
    try:
        env.db.fetch("CREATE TRIGGER langsam BEFORE DELETE ON immo.projects "
                     "FOR EACH ROW EXECUTE FUNCTION public.langsam()")
        with limited(env, request_timeout_s=1.0) as small:
            assert small.call(t.users["owner"], "DELETE", f"/v1/projects/{t.project}").status_code == 204
    finally:
        env.db.fetch("DROP FUNCTION public.langsam CASCADE")


def test_shared_transfer_holds_its_slot_until_the_end(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = with_room(env, env.tenant())
    created = env.ok(t.users["owner"], "POST", f"/v1/projects/{t.project}/shares", json=share_body(t))
    limiter, seen = env.app.state.limiter, []

    async def read(_: FileStore, key: str) -> tuple[int, AsyncIterator[bytes]]:
        async def chunks() -> AsyncIterator[bytes]:
            seen.append(limiter._active.get("shared"))
            yield b"x"

        return 1, chunks()

    monkeypatch.setattr(FileStore, "read", read)
    path = f"/v1/shared/objects/{created['share']['items'][0]['id']}"
    assert env.client.get(path, headers={"X-Share-Token": created["token"]}).content == b"x"
    assert seen == [1] and "shared" not in limiter._active


def test_rows_written_before_new_model_fields_still_load(env: Env) -> None:
    """`Sighting.edges` kam später hinzu; ältere Zeilen kennen das Feld nicht."""
    t = with_room(env, env.tenant())
    owner, path = t.users["owner"], f"/v1/buildings/{t.building}"
    deleted = env.ok(owner, "POST", f"{path}/operations", json={
        "baseRevision": t.revision, "operations": [{"op": "DeleteElement", "elementId": "o1"}]})
    (row,) = env.db.fetch("SELECT seq, document FROM immo.revisions WHERE building_id = $1 AND id = $2",
                          t.building, deleted["revision"])
    old = row["document"].replace(',"edges":[]', "")
    assert "sightings" in old and old != row["document"] and '"edges"' not in old
    env.db.fetch("UPDATE immo.revisions SET document = $3 WHERE building_id = $1 AND seq = $2",
                 t.building, row["seq"], old)
    changed = env.ok(owner, "POST", f"{path}/operations", json={
        "baseRevision": deleted["revision"],
        "operations": [{"op": "SetAttribute", "elementId": "lvl1", "field": "index", "value": 2}]})
    env.ok(owner, "POST", f"{path}/restore",
           json={"baseRevision": changed["revision"], "revisionId": deleted["revision"]})


def test_transfer_budget_follows_size(env: Env) -> None:
    settings = env.settings
    assert settings.transfer_budget_s(0) == 30 and settings.transfer_budget_s(10_000_000) == 130
    assert settings.transfer_budget_s(10**10) == settings.transfer_timeout_s


def test_upload_address_ends_with_the_right(env: Env) -> None:
    t = env.tenant()
    url = announce(env, t.users["editor"], t.project, picture()).json()["uploadUrl"]
    env.ok(t.users["owner"], "PUT", f"/v1/organizations/{t.org}/members/{t.ids['editor']}", json={"role": "viewer"})
    assert send(env, url, picture()).status_code == 404 and objects(env, t.org) == []


def test_models_are_loaded_only_with_a_slot(env: Env) -> None:
    """S-7"""
    with limited(env, model_workers=1) as small:
        assert small.client.portal is not None
        limiter, loaded = small.app.state.limiter, []

        async def load() -> tuple[str, str]:
            loaded.append(1)
            return "b1", "Haus"

        async def run() -> None:
            async with limiter._slots.hold():
                waiting = asyncio.create_task(limiter.compute(uuid4(), modeling.create, load))
                await asyncio.sleep(0.1)
                assert not loaded
            assert (await waiting)["parentId"] is None and loaded

        small.client.portal.call(run)


def test_open_proxy_trust_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """S-6"""
    for arguments in (["--forwarded-allow-ips", "*"], ["--forwarded-allow-ips=10.0.0.1,*"],
                      ["--forwarded-allow-ips=0.0.0.0/0"]):
        with pytest.raises(RuntimeError):
            _refuse_open_proxy(arguments)
    _refuse_open_proxy(["--factory", "x", "--forwarded-allow-ips", "10.0.0.1"])
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    with pytest.raises(RuntimeError):
        _refuse_open_proxy([])
