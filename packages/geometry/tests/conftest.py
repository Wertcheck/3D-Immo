import os
import sys

HERE = os.path.dirname(__file__)
sys.path[:0] = [HERE, os.path.join(HERE, "..", "src")]
if os.path.isdir(MODEL := os.path.join(HERE, "..", "..", "building-model", "src")):
    sys.path.insert(0, MODEL)
