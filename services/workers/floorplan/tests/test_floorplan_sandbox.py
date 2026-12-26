"""Läuft die Analyse unter der Sperre und den Grenzen der vorhandenen Sandbox (services/api)?"""

import json
import platform
import subprocess
import sys
from pathlib import Path

import pytest

from immo_floorplan import Analysis
from synth import make_sample, style_of

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[2]
PROGRAM = """
import os, sys
os.environ["OPENBLAS_NUM_THREADS"] = "1"
sys.path[:0] = {paths!r}
import immo_floorplan
from immo_api import sandbox
data = sys.stdin.buffer.read()
sandbox.lock_down()
try:
    found = (immo_floorplan.analyze_pdf if data.startswith(b"%PDF") else immo_floorplan.analyze_image)(data)
    out = found.model_dump_json()
except immo_floorplan.PlanRejected as error:
    out = '{{"rejected": true}}'
os.write(1, out.encode())
os._exit(0)
"""


@pytest.mark.skipif(sys.platform != "linux" or platform.machine() not in ("x86_64", "aarch64"), reason="nur Linux")
@pytest.mark.parametrize(("style", "seed", "form"), [("moebliert", 6000, "pdf"), ("schraeg", 9001, "raster"), ("jpeg", 11000, "raster")])
def test_runs_inside_the_api_sandbox(style: str, seed: int, form: str) -> None:
    paths = [str(HERE / "src"), str(ROOT / "packages/building-model/src"), str(ROOT / "services/api/src")]
    done = subprocess.run([sys.executable, "-B", "-I", "-c", PROGRAM.format(paths=paths)], env={}, cwd="/", capture_output=True, timeout=60,
                          input=make_sample(seed, style_of(style, seed), form).data)
    assert done.returncode == 0, done.stderr[-500:]
    assert "rejected" not in json.loads(done.stdout)
    assert Analysis.model_validate_json(done.stdout).rooms
