import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parents[1]
for folder in (HERE / "src", HERE / "bench", ROOT / "packages/building-model/src"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
