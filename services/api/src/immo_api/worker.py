"""Kindprozesse: Rechenprozess für das Modell und Dateiprüfung. Beide lassen sich jederzeit beenden.

Kinder erhalten keine Umgebungsvariablen und damit keine Geheimnisse der API.
Als Modul gestartet ist diese Datei der Rechenprozess: je Auftrag Länge (4 Byte) und JSON, ebenso die Antwort.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import resource
import sys
from asyncio.subprocess import DEVNULL, PIPE, Process
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from .problems import Problem

MODEL_MEMORY_BYTES = 2 * 1024**3
MAX_ANSWER_BYTES = 256 * 1024**2
PREVIEW_BYTES = 20 * 1024**2
"""Mehr als ein unkomprimiertes PNG der Vorschaugrösse."""
ANALYSIS_BYTES = 1024**2
"""Mehr als eine `Analysis` an allen ihren Obergrenzen."""
PLANBOX = "immo_api.planbox"
_PYTHON = (sys.executable, *(["-B"] if sys.dont_write_bytecode else []))
SANDBOX = Path(__file__).with_name("sandbox.py")


def _environment() -> dict[str, str]:
    """Nur Suchpfad und Threadzahl; ein BLAS mit vielen Threads sprengte die Speichergrenze."""
    return {"PYTHONPATH": os.pathsep.join(os.path.abspath(p) for p in sys.path if p), "OPENBLAS_NUM_THREADS": "1"}


def _kill(process: Process) -> None:
    try:
        process.kill()
    except ProcessLookupError:
        pass


class ModelProcess:
    def __init__(self, process: Process) -> None:
        self._process = process

    @classmethod
    async def start(cls) -> ModelProcess:
        return cls(await asyncio.create_subprocess_exec(
            *_PYTHON, "-P", "-m", __name__, stdin=PIPE, stdout=PIPE, stderr=DEVNULL,
            env=_environment()))

    @property
    def alive(self) -> bool:
        return self._process.returncode is None

    async def call(self, function: Callable[..., Any], *args: Any) -> Any:
        """Nach jeder Ausnahme ausser Problem ist der Prozess unbrauchbar und muss beendet werden."""
        stdin, stdout = cast(asyncio.StreamWriter, self._process.stdin), cast(asyncio.StreamReader, self._process.stdout)
        message = json.dumps([function.__module__, function.__qualname__, args]).encode()
        stdin.write(len(message).to_bytes(4) + message)
        await stdin.drain()
        size = int.from_bytes(await stdout.readexactly(4))
        if size > MAX_ANSWER_BYTES:
            raise ConnectionError
        answer = json.loads(await stdout.readexactly(size))
        if "problem" in answer:
            status, detail, extra = answer["problem"]
            raise Problem(status, detail, **extra)
        if "error" in answer:
            raise RuntimeError(f"Rechenprozess: {answer['error']}")  # nur der Typ, keine Inhalte
        return answer["result"]

    async def stop(self) -> None:
        _kill(self._process)
        await self._process.wait()


async def _exchange(process: Process, data: bytes, limit: int) -> bytes:
    """Wie `communicate`, aber mit Obergrenze für die Ausgabe; darüber EOFError."""
    stdin, stdout = cast(asyncio.StreamWriter, process.stdin), cast(asyncio.StreamReader, process.stdout)

    async def feed() -> None:
        try:
            stdin.write(data)
            await stdin.drain()
            stdin.close()
        except ConnectionError:
            pass  # Kind ist schon beendet; sein Ergebnis entscheidet

    feeding = asyncio.create_task(feed())
    try:
        out = bytearray()
        while chunk := await stdout.read(256 * 1024):
            out += chunk
            if len(out) > limit:
                raise EOFError
        await process.wait()
        return bytes(out)
    finally:
        feeding.cancel()
        await asyncio.gather(feeding, return_exceptions=True)


async def inspect_file(content_type: str, data: bytes, timeout_s: float) -> tuple[dict[str, Any], bytes, bytes]:
    """(Angaben, Vorschau-PNG, bereinigtes Original). Alles ausser einem klaren Erfolg ist eine Ablehnung."""
    process = await asyncio.create_subprocess_exec(
        *_PYTHON, "-I", str(SANDBOX), content_type, stdin=PIPE, stdout=PIPE, stderr=DEVNULL, env={}, cwd="/")
    try:
        async with asyncio.timeout(timeout_s):
            out = await _exchange(process, data, len(data) + PREVIEW_BYTES)
    except TimeoutError:
        raise Problem(422, "Datei abgewiesen: Prüfung dauert zu lange") from None
    except EOFError:
        raise Problem(422, "Datei abgewiesen: Prüfung abgebrochen") from None
    finally:
        _kill(process)
        await process.wait()
    if process.returncode == 3:
        raise Problem(503, "Dateiprüfung nicht verfügbar")
    try:
        header, _, body = out.partition(b"\n")
        info = json.loads(header)
        if "rejected" in info:
            raise Problem(422, f"Datei abgewiesen: {str(info['rejected'])[:200]}")
        preview, clean = body[:info["preview"]], body[info["preview"]:]
        if process.returncode or len(clean) != info["original"] or not preview or not clean:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise Problem(422, "Datei abgewiesen: Prüfung abgebrochen") from None
    return info, preview, clean


async def analyze_plan(data: bytes, timeout_s: float) -> bytes:
    """Ungeprüfte Ausgabe von `planbox`. EOFError: abgestürzt oder zu viel Ausgabe."""
    process = await asyncio.create_subprocess_exec(
        *_PYTHON, "-s", "-P", "-m", PLANBOX, stdin=PIPE, stdout=PIPE, stderr=DEVNULL, env=_environment(), cwd="/")
    try:
        async with asyncio.timeout(timeout_s):
            out = await _exchange(process, data, ANALYSIS_BYTES)
    except TimeoutError:
        raise Problem(422, "Analyse dauert zu lange") from None
    finally:
        _kill(process)
        await process.wait()
    if process.returncode == 3:
        raise Problem(503, "Analyse nicht verfügbar")
    if process.returncode:
        raise EOFError
    return out


def _serve() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (MODEL_MEMORY_BYTES, MODEL_MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    requests, answers = sys.stdin.buffer, sys.stdout.buffer
    while header := requests.read(4):
        module, name, args = json.loads(requests.read(int.from_bytes(header)))
        try:
            answer = {"result": getattr(importlib.import_module(module), name)(*args)}
        except Problem as problem:
            answer = {"problem": [problem.status, problem.detail, problem.extra]}
        except MemoryError:
            answer = {"problem": [422, "Berechnung zu aufwendig", {}]}
        except Exception as error:  # noqa: BLE001 - Grenze des Prozesses
            answer = {"error": type(error).__name__}
        message = json.dumps(answer).encode()
        answers.write(len(message).to_bytes(4) + message)
        answers.flush()


if __name__ == "__main__":
    importlib.import_module("immo_api.modeling")  # vorab laden, solange niemand wartet
    importlib.import_module("immo_api.designing")
    _serve()
