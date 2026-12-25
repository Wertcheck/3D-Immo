import os
import sys

from hypothesis import HealthCheck, settings

sys.path.insert(0, os.path.dirname(__file__))

# Abnahme (Roadmap Phase 1): IMMO_PROPERTY_EXAMPLES=10000
settings.register_profile(
    "immo",
    max_examples=int(os.environ.get("IMMO_PROPERTY_EXAMPLES", "200")),
    deadline=None,
    database=None,  # keine Caches ins Repo
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("immo")
