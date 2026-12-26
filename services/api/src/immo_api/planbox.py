"""Analysiert einen Grundriss. Läuft nur als eigenes Programm (worker.analyze_plan), gesperrt wie die Dateiprüfung.

Eingabe: Datei auf stdin. Ausgabe: `Analysis` als JSON oder {"rejected": Grund}. Ohne Sperre Code 3.
"""

from __future__ import annotations

import json
import os
import sys

import immo_floorplan  # lädt alles, was nach der Sperre nicht mehr geht

from .sandbox import lock_down


def main() -> int:
    data = sys.stdin.buffer.read()
    os.nice(10)  # die API geht vor
    try:
        lock_down()
    except Exception:  # noqa: BLE001 - jede Ursache heisst: keine Analyse
        return 3
    analyze = immo_floorplan.analyze_pdf if data.startswith(b"%PDF-") else immo_floorplan.analyze_image
    try:
        out = analyze(data).model_dump_json()
    except immo_floorplan.PlanRejected as error:
        out = json.dumps({"rejected": str(error)})
    view = memoryview(out.encode())
    while view:
        view = view[os.write(1, view):]
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception:  # noqa: BLE001
        code = 1
    os._exit(code)  # ohne Aufräumen der Bibliotheken
