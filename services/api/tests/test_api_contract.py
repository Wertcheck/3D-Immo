"""Der API-Vertrag ist eingecheckt; jede Änderung fällt im Diff von `openapi.json` auf.

Bewusst geändert: IMMO_UPDATE_OPENAPI=1 python -B -m pytest -p no:cacheprovider services/api/tests/test_api_contract.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from apisupport import Env

CONTRACT = Path(__file__).resolve().parents[1] / "openapi.json"


def test_openapi_matches_the_checked_in_contract(env: Env) -> None:
    current = json.dumps(env.app.openapi(), ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if os.environ.get("IMMO_UPDATE_OPENAPI") == "1":
        CONTRACT.write_text(current, encoding="utf-8")
    assert json.loads(current) == json.loads(CONTRACT.read_text(encoding="utf-8")), "Vertrag geändert, siehe Dateikopf"
