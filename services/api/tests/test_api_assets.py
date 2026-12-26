"""Uploads: Signatur, Quarantäne, Prüfung, Vorschau statt Original, Schaddateien."""

from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import subprocess
import sys
import time
import zlib
from collections.abc import Iterator
from typing import Any

import pypdfium2  # type: ignore[import-untyped]
import pytest
from apisupport import Env, announce, objects, picture, ready_asset, send
from immo_api.worker import SANDBOX
from PIL import Image


def pdf(pages: int = 1, size: tuple[float, float] = (595, 842)) -> bytes:
    document, out = pypdfium2.PdfDocument.new(), io.BytesIO()
    for _ in range(pages):
        document.new_page(*size)
    document.save(out)
    return out.getvalue()


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def bomb_png(width: int, height: int, *, rows: int = 0) -> bytes:
    header = chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    data = chunk(b"IDAT", zlib.compress(b"\0" * (rows * (width * 3 + 1)), 9))
    return b"\x89PNG\r\n\x1a\n" + header + data + chunk(b"IEND", b"")


def photo_with_metadata() -> bytes:
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "GEHEIMKAMERA"
    exif.get_ifd(0x8769)[0x920A] = 4.5
    exif.get_ifd(0x8825)[1] = "N"
    exif.get_ifd(0x8825)[2] = (48.0, 8.0, 14.0)
    data = picture("JPEG", (3000, 1500), exif=exif, comment=b"GEHEIMKOMMENTAR")
    return data + b"ftypmp42GEHEIMVIDEO"  # wie bei "bewegten" Fotos angehängt


def test_upload_flow_and_preview(env: Env) -> None:
    t = env.tenant()
    editor, data = t.users["editor"], picture()
    created = announce(env, editor, t.project, data).json()
    asset = created["asset"]
    path = f"/v1/assets/{asset['id']}"
    assert asset["status"] == "pending" and asset["info"] is None
    assert env.call(editor, "POST", f"{path}/complete").status_code == 409  # noch nicht hochgeladen
    assert send(env, created["uploadUrl"], data).status_code == 204
    for part in ("preview", "original"):  # Quarantäne: vor der Prüfung für niemanden abrufbar
        assert env.call(t.users["owner"], "GET", f"{path}/{part}").status_code == 409
    done = env.ok(editor, "POST", f"{path}/complete")
    assert done["status"] == "ready"
    assert done["info"] == {"width": 300, "height": 200, "unit": "px", "orientation": 1, "pages": 1,
                            "previewWidth": 300, "previewHeight": 200}
    assert env.ok(editor, "GET", path) == done == env.ok(editor, "POST", f"{path}/complete")
    assert env.ok(editor, "GET", f"/v1/projects/{t.project}/assets")["items"] == [done]
    assert "key" not in json.dumps(done).lower()
    preview = env.call(editor, "GET", f"{path}/preview")
    assert preview.headers["content-type"] == "image/png" and preview.headers["cache-control"] == "no-store"
    assert Image.open(io.BytesIO(preview.content)).size == (300, 200)
    original = env.call(t.users["owner"], "GET", f"{path}/original")
    assert hashlib.sha256(original.content).hexdigest() == done["sha256"] and len(original.content) == done["size"]
    assert original.headers["content-disposition"].startswith("attachment;")
    assert original.headers["x-content-type-options"] == "nosniff"
    assert {p.parent.name for p in objects(env, t.org)} == {"original", "preview"}  # Quarantäne geräumt
    actions = [r["action"] for r in env.db.fetch(
        "SELECT action FROM immo.audit_log WHERE target_id = $1 ORDER BY id", asset["id"])]
    assert actions == ["asset.created", "asset.ready", "asset.previewed", "asset.downloaded"]


def test_signed_url_covers_exactly_one_upload(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t, other = env.tenant(), env.tenant()
    data = picture()
    url = announce(env, t.users["owner"], t.project, data).json()["uploadUrl"]
    foreign = announce(env, other.users["owner"], other.project, data).json()["uploadUrl"]
    signature = re.search(r"signature=(\w+)", url)
    assert signature
    lifetime = int(re.search(r"expires=(\d+)", url)[1])  # type: ignore[index]
    assert lifetime - time.time() <= 300
    for bad in (
        re.sub(r"signature=\w+", "signature=" + "0" * 64, url),
        re.sub(r"signature=\w+", "signature=%C3%A4", url),
        re.sub(r"signature=\w+", signature[0], foreign),  # Signatur eines anderen Objekts
        re.sub(r"size=\d+", "size=39000000", url),
        re.sub(r"expires=\d+", f"expires={lifetime + 9999}", url),
        url.replace("image%2Fpng", "application%2Fpdf"),
        url.replace(t.org, other.org),
    ):
        response = send(env, bad, data)
        assert response.status_code == 403, (bad, response.text)
    assert send(env, url.split("?")[0], data).status_code == 422
    monkeypatch.setattr(time, "time", lambda: lifetime)
    assert send(env, url, data).status_code == 403  # abgelaufen
    monkeypatch.undo()
    assert objects(env, t.org) == objects(env, other.org) == []


def test_upload_rejects_wrong_bytes(env: Env) -> None:
    t = env.tenant()
    data = picture()
    url = announce(env, t.users["owner"], t.project, data).json()["uploadUrl"]
    changed = data[:-1] + bytes([data[-1] ^ 1])
    for sent, content_type, status in ((changed, "image/png", 422), (data[:-1], "image/png", 422),
                                       (data + b"x", "image/png", 413), (data, "text/html", 415)):
        assert send(env, url, sent, content_type).status_code == status
    assert objects(env, t.org) == [] and objects(env, "parts") == []
    assert send(env, url, data).status_code == 204


def test_upload_after_delete_or_completion_leaves_no_object(env: Env) -> None:
    t = env.tenant()
    data = picture()
    created = announce(env, t.users["owner"], t.project, data).json()
    env.ok(t.users["owner"], "DELETE", f"/v1/assets/{created['asset']['id']}")
    assert send(env, created["uploadUrl"], data).status_code == 404
    assert objects(env, t.org) == []


@pytest.mark.parametrize("change", [
    {"size": 40_000_001}, {"size": 0}, {"contentType": "image/heic"}, {"contentType": "video/mp4"},
    {"contentType": "image/svg+xml"}, {"kind": "scan"}, {"kind": "photo", "contentType": "application/pdf"},
    {"sha256": "x"}, {"name": "a\nb"}, {"tenantId": "x"}])
def test_announcement_limits(env: Env, change: dict[str, Any]) -> None:
    t = env.tenant()
    status = 413 if change == {"size": 40_000_001} else 422
    assert announce(env, t.users["owner"], t.project, picture(), **change).status_code == status


def _bad_files() -> Iterator[tuple[str, bytes, str]]:
    yield "falsche_magic_bytes", picture("JPEG"), "image/png"
    yield "html_als_pdf", b"<script>alert(1)</script>", "application/pdf"
    yield "gif", picture("GIF"), "image/png"
    yield "png_pixelzahl", bomb_png(60_000, 60_000), "image/png"
    yield "png_bombe", bomb_png(19_000, 19_000, rows=19_000), "image/png"
    yield "png_beschaedigt", (lambda d: d[:60] + bytes([d[60] ^ 255]) + d[61:])(picture()), "image/png"
    yield "png_abgeschnitten", picture()[:-20], "image/png"
    yield "jpeg_abgeschnitten", picture("JPEG", (900, 900))[:-400], "image/jpeg"
    yield "jpeg_nur_kopf", b"\xff\xd8\xff", "image/jpeg"
    yield "pdf_defekt", b"%PDF-1.7\n1 0 obj\n<<", "application/pdf"
    yield "pdf_seiten", pdf(51), "application/pdf"
    yield "pdf_riesenseite", pdf(size=(200_000, 200_000)), "application/pdf"


@pytest.mark.parametrize("data,content_type", [pytest.param(d, c, id=n) for n, d, c in _bad_files()])
def test_harmful_files_are_rejected_and_removed(env: Env, data: bytes, content_type: str) -> None:
    t = env.tenant()
    owner = t.users["owner"]
    created = announce(env, owner, t.project, data, content_type).json()
    assert send(env, created["uploadUrl"], data, content_type).status_code == 204
    path = f"/v1/assets/{created['asset']['id']}"
    response = env.call(owner, "POST", f"{path}/complete")
    assert response.status_code == 422 and response.json()["detail"].startswith("Datei abgewiesen"), response.text
    assert env.ok(owner, "GET", path)["status"] == "rejected"
    assert env.call(owner, "POST", f"{path}/complete").status_code == 422
    assert env.call(owner, "GET", f"{path}/original").status_code == 409
    assert objects(env, t.org) == []


def test_metadata_location_and_trailing_video_are_removed(env: Env) -> None:
    t = env.tenant()
    data = photo_with_metadata()
    asset = ready_asset(env, t, data, "image/jpeg")
    assert asset["info"]["orientation"] == 6
    assert (asset["info"]["width"], asset["info"]["height"]) == (1500, 3000)
    assert (asset["info"]["previewWidth"], asset["info"]["previewHeight"]) == (1024, 2048)
    preview = env.call(t.users["editor"], "GET", f"/v1/assets/{asset['id']}/preview").content
    original = env.call(t.users["owner"], "GET", f"/v1/assets/{asset['id']}/original").content
    assert b"GEHEIM" in data and b"GEHEIM" not in preview + original
    kinds = re.findall(rb"(IHDR|PLTE|tEXt|zTXt|iTXt|eXIf|iCCP|tIME)", preview)
    assert kinds == [b"IHDR"]
    kept = Image.open(io.BytesIO(original))
    assert kept.size == (3000, 1500)
    assert kept.getexif()[0x0112] == 6 and kept.getexif().get_ifd(0x8769) == {0x920A: 4.5}
    assert not kept.getexif().get_ifd(0x8825)
    assert Image.open(io.BytesIO(data)).convert("RGB").tobytes() == kept.convert("RGB").tobytes()  # verlustfrei


def test_pdf_preview_is_a_picture_of_fixed_size(env: Env) -> None:
    t = env.tenant()
    asset = ready_asset(env, t, pdf(3), "application/pdf")
    assert asset["info"]["pages"] == 3 and asset["info"]["unit"] == "pt"
    preview = env.call(t.users["editor"], "GET", f"/v1/assets/{asset['id']}/preview").content
    assert max(Image.open(io.BytesIO(preview)).size) == 2048 and b"%PDF" not in preview


def test_time_limit_of_inspection_rejects(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    t = env.tenant()
    created = announce(env, t.users["owner"], t.project, picture()).json()
    send(env, created["uploadUrl"], picture())
    monkeypatch.setattr(env.app.state.limiter, "_inspection_timeout_s", 0.001)
    response = env.call(t.users["owner"], "POST", f"/v1/assets/{created['asset']['id']}/complete")
    assert response.status_code == 422 and objects(env, t.org) == []


PROBE = """
import json, os, runpy, socket, subprocess, sys
box = runpy.run_path(sys.argv[1])
box["lock_down"]()
def blocked(action):
    try:
        action()
    except (OSError, MemoryError):
        return True
    return False
print(json.dumps([
    blocked(lambda: socket.socket(socket.AF_INET)),
    blocked(lambda: socket.socket(socket.AF_UNIX)),
    blocked(lambda: open("/etc/passwd")),
    blocked(lambda: open("/tmp/immo-probe", "w")),
    blocked(lambda: subprocess.run(["/bin/true"])),
    blocked(os.fork),
    blocked(lambda: os.kill(os.getppid(), 0)),
    blocked(lambda: bytearray(2 * 1024**3)),
    not [n for n in os.environ if n != "LC_CTYPE"],
]))
"""


def test_sandbox_has_no_network_files_processes_or_secrets() -> None:
    done = subprocess.run([sys.executable, "-B", "-I", "-c", PROBE, str(SANDBOX)], capture_output=True, env={},
                          check=True)
    assert json.loads(done.stdout) == [True] * 9, done.stdout


def test_missing_sandbox_is_unavailable_not_accepted(env: Env, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from immo_api import worker

    broken = tmp_path / "sandbox.py"
    broken.write_text(SANDBOX.read_text(encoding="utf-8").replace('"x86_64":', '"x":').replace('"aarch64":', '"a":'))
    monkeypatch.setattr(worker, "SANDBOX", broken)
    t = env.tenant()
    created = announce(env, t.users["owner"], t.project, picture()).json()
    send(env, created["uploadUrl"], picture())
    path = f"/v1/assets/{created['asset']['id']}"
    assert env.call(t.users["owner"], "POST", f"{path}/complete").status_code == 503
    assert env.ok(t.users["owner"], "GET", path)["status"] == "pending"
    monkeypatch.undo()
    assert env.ok(t.users["owner"], "POST", f"{path}/complete")["status"] == "ready"
