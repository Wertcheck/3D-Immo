"""Prüft eine hochgeladene Datei und erzeugt die Vorschau. Läuft nur als eigenes Programm (worker.inspect_file).

Eingabe: Datei auf stdin. Ausgabe: eine JSON-Zeile, dann Vorschau-PNG und Original ohne Metadaten.
Vor dem Parsen sperrt seccomp alles ausser Speicher und offenen Deskriptoren: kein Netz, keine Dateien, kein
Programmstart. Ohne diese Sperre (kein Linux) endet das Programm mit Code 3 und nichts wird geprüft.
Kein Import aus immo_api: der Prozess soll nichts von der Anwendung kennen.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import resource
import socket
import struct
import sys
from collections.abc import Iterable
from io import BytesIO
from typing import Any

import pypdfium2  # type: ignore[import-untyped]
from PIL import Image, ImageOps, JpegImagePlugin, PngImagePlugin, TiffImagePlugin  # noqa: F401 - vor der Sperre laden

MAX_PIXELS = 50_000_000
MAX_SIDE = 20_000
MAX_PAGES = 50
MAX_PAGE_PT = 14_400
PREVIEW_SIDE = 2048
MEMORY_BYTES = 1024**3
CPU_SECONDS = 15

#: read, write, close, fstat, lseek, mmap, mprotect, munmap, brk, rt_sigaction, rt_sigprocmask, rt_sigreturn, mremap,
#: madvise, sched_yield, exit, exit_group, futex, clock_gettime, getrandom
_ALLOWED = {
    "x86_64": (0xC000003E, (0, 1, 3, 5, 8, 9, 10, 11, 12, 13, 14, 15, 25, 28, 24, 60, 231, 202, 228, 318)),
    "aarch64": (0xC00000B7, (63, 64, 57, 80, 62, 222, 226, 215, 214, 134, 135, 139, 216, 233, 124, 93, 94, 98, 113, 278)),
}


class Rejected(Exception):
    pass


def lock_down() -> None:
    """Grenzen setzen und per seccomp sperren; wirft, wenn die Sperre nicht nachweislich wirkt."""
    for limit, value in ((resource.RLIMIT_AS, MEMORY_BYTES), (resource.RLIMIT_CPU, CPU_SECONDS),
                         (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0)):
        resource.setrlimit(limit, (value, value))
    arch, allowed = _ALLOWED[platform.machine()]
    # struct sock_filter {code, jt, jf, k}: Architektur prüfen, dann Positivliste, sonst EPERM
    program = [(0x20, 0, 0, 4), (0x15, 1, 0, arch), (0x06, 0, 0, 0x80000000), (0x20, 0, 0, 0)]
    for number in allowed:
        program += [(0x15, 0, 1, number), (0x06, 0, 0, 0x7FFF0000)]
    program.append((0x06, 0, 0, 0x00050001))
    code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *line) for line in program))
    filter_ = ctypes.create_string_buffer(struct.pack("HP", len(program), ctypes.addressof(code)))
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
    if prctl(38, 1, None, 0, 0) or prctl(22, 2, ctypes.addressof(filter_), 0, 0):
        raise OSError("seccomp nicht verfügbar")
    for attempt in (lambda: socket.socket(), lambda: os.open("/", os.O_RDONLY)):
        try:
            attempt()
        except PermissionError:
            continue
        raise OSError("seccomp wirkt nicht")


def clean_png(data: bytes) -> bytes:
    """Nur Bilddaten und Farbangaben; Text, EXIF, Animation und Anhängsel entfallen."""
    out, pos = [data[:8]], 8
    while True:
        if pos + 12 > len(data):
            raise Rejected("unvollständig")
        end = pos + 12 + int.from_bytes(data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        if end > len(data):
            raise Rejected("unvollständig")
        if kind in (b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"pHYs"):
            out.append(data[pos:end])
        if kind == b"IEND":
            return b"".join(out)
        pos = end


def _camera(segment: bytes) -> bytes | None:
    """EXIF auf Lage und Brennweite verkürzt; insbesondere ohne Standort, Zeit und Gerät."""
    try:
        source, target = Image.Exif(), Image.Exif()
        source.load(segment)
        if 0x0112 in source:
            target[0x0112] = int(source[0x0112])
        details = source.get_ifd(0x8769)
        kept: dict[int, Any] = {tag: details[tag] for tag in (0x920A, 0xA405) if tag in details}
        if kept:
            target.get_ifd(0x8769).update(kept)
        if not dict(target) and not kept:
            return None
        body = b"Exif\0\0" + target.tobytes().removeprefix(b"Exif\0\0")
        return b"\xff\xe1" + (len(body) + 2).to_bytes(2) + body
    except Exception:  # noqa: BLE001 - defekte Metadaten entfallen
        return None


def clean_jpeg(data: bytes) -> bytes:
    """Kopiert Bildsegmente bis EOI; Anhängsel (z. B. eingebettetes Video) und Metadaten entfallen."""
    out, pos, camera = [data[:2]], 2, None
    while True:
        while data[pos:pos + 2] == b"\xff\xff":
            pos += 1
        if pos + 2 > len(data) or data[pos] != 0xFF:
            raise Rejected("unvollständig")
        marker = data[pos + 1]
        if marker == 0xD9:
            out.append(b"\xff\xd9")
            if camera:
                out.insert(2 if out[1][1] == 0xE0 else 1, camera)
            return b"".join(out)
        end = pos + 2 + int.from_bytes(data[pos + 2:pos + 4])
        if end < pos + 4 or end > len(data):
            raise Rejected("unvollständig")
        segment, content = data[pos:end], data[pos + 4:end]
        if marker == 0xE1 and content.startswith(b"Exif\0\0") and camera is None:
            camera = _camera(content)
        application = 0xE0 <= marker <= 0xEF or marker == 0xFE
        if not application or (marker == 0xE0 and content.startswith(b"JFIF\0")) or (
                marker == 0xE2 and content.startswith(b"ICC_PROFILE\0")) or (
                marker == 0xEE and content.startswith(b"Adobe")):
            out.append(segment)
        pos = end
        if marker == 0xDA:  # Bilddaten: bis zum nächsten echten Marker
            end = data.find(b"\xff", pos)
            while end >= 0 and data[end + 1:end + 2] and (data[end + 1] == 0 or 0xD0 <= data[end + 1] <= 0xD7):
                end = data.find(b"\xff", end + 2)
            if end < 0:
                raise Rejected("unvollständig")
            out.append(data[pos:end])
            pos = end


def _png(image: Image.Image) -> bytes:
    if image.mode.startswith(("I", "F")):  # 16 Bit auf 8 Bit
        image = image.convert("I").point(lambda v: v * (1 / 256)).convert("L")
    if "A" in image.getbands() or "transparency" in image.info:
        image = image.convert("RGBA")
        white = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(white, image)
    image = image.convert("RGB")
    image.info = {}  # sonst schriebe Pillow z. B. das Farbprofil mit
    out = BytesIO()
    image.save(out, "PNG", compress_level=3)
    return out.getvalue()


def inspect_image(name: str, data: bytes) -> tuple[dict[str, Any], bytes]:
    image = Image.open(BytesIO(data), formats=[name])
    width, height = image.size
    if width * height > MAX_PIXELS or max(width, height) > MAX_SIDE:
        raise Rejected("zu viele Pixel")
    orientation = image.getexif().get(0x0112, 1) if name == "JPEG" else 1
    if orientation not in range(1, 9):
        orientation = 1
    if name == "JPEG":
        image.draft("RGB", (PREVIEW_SIDE, PREVIEW_SIDE))
    image.load()
    # reducing_gap hält grosse Bilder im Speicherlimit
    image.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), reducing_gap=2.0)
    upright = ImageOps.exif_transpose(image)
    if orientation >= 5:
        width, height = height, width
    info = {"width": width, "height": height, "unit": "px", "orientation": orientation, "pages": 1,
            "previewWidth": upright.width, "previewHeight": upright.height}
    return info, _png(upright)


def inspect_pdf(data: bytes) -> tuple[dict[str, Any], bytes]:
    document = pypdfium2.PdfDocument(data)  # verschlüsselte Dateien scheitern hier
    pages = len(document)
    if not 1 <= pages <= MAX_PAGES:
        raise Rejected("Seitenzahl nicht zulässig")
    page = document[0]
    width, height = page.get_size()
    if not (1 <= min(width, height) and max(width, height) <= MAX_PAGE_PT):
        raise Rejected("Seitengröße nicht zulässig")
    image = page.render(scale=PREVIEW_SIDE / max(width, height)).to_pil()
    image.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE))
    info = {"width": round(width, 2), "height": round(height, 2), "unit": "pt", "orientation": 1, "pages": pages,
            "previewWidth": image.width, "previewHeight": image.height}
    return info, _png(image)


def inspect(content_type: str, data: bytes) -> tuple[dict[str, Any], bytes, bytes]:
    if content_type == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n"):
        clean = clean_png(data)
        return *inspect_image("PNG", clean), clean
    if content_type == "image/jpeg" and data.startswith(b"\xff\xd8\xff"):
        clean = clean_jpeg(data)
        return *inspect_image("JPEG", clean), clean
    if content_type == "application/pdf" and data.startswith(b"%PDF-"):
        return *inspect_pdf(data), data
    raise Rejected("Inhalt passt nicht zum Dateityp")


def _write(parts: Iterable[bytes]) -> None:
    for part in parts:
        view = memoryview(part)
        while view:
            view = view[os.write(1, view):]


def main() -> int:
    data = sys.stdin.buffer.read()
    Image.MAX_IMAGE_PIXELS = None  # eigene Grenze in inspect_image, vor dem Dekodieren
    try:
        lock_down()
    except Exception:  # noqa: BLE001 - jede Ursache heisst: keine Prüfung
        return 3
    try:
        info, preview, clean = inspect(sys.argv[1], data)
    except Rejected as error:
        _write([json.dumps({"rejected": str(error)}).encode() + b"\n"])
    except Exception:  # noqa: BLE001 - jede Störung beim Parsen ist eine Ablehnung
        _write([b'{"rejected": "Datei ist defekt oder nicht unterst\\u00fctzt"}\n'])
    else:
        info |= {"preview": len(preview), "original": len(clean)}
        _write([json.dumps(info).encode() + b"\n", preview, clean])
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # ohne Aufräumen der Bibliotheken
