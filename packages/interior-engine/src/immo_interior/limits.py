"""Grenzen und Regelwerte. Keine Bauvorschrift; Startwerte, fachlich noch zu prüfen."""

PASSAGE_MM = 700
WINDOW_ZONE_MM = 300
"""So weit vor einem Fenster darf nichts über die Brüstung ragen."""
MOUNT_MM = 50
OVERHEAD_MM = 1900
"""Körper, die höher beginnen, stören beim Gehen nicht."""
CELL_MM = 100
"""Raster der Durchgangsprüfung. Unter 600 mm sicher erkannt, ab 700 mm nicht gemeldet, dazwischen je nach Lage."""

MAX_ROOMS = 500
MAX_FURNITURE_PER_ROOM = 80
MAX_LIGHTS_PER_ROOM = 30
MAX_SURFACES_PER_ROOM = 300
MAX_OBJECTS = 500
"""Möbel und Leuchten je Variante."""
MAX_OPERATIONS = 200
MAX_WISH_TEXT = 2000
MAX_BUDGET = 10_000_000
MAX_CELLS = 40_000
MAX_PASSAGE_BODIES = 300
MAX_CANDIDATES = 600
"""Lagen je Objekt und Anker."""
MAX_STEPS = 40
MAX_OPTIONS = 8
MAX_TRIES = 10_000
"""Geprüfte Lagen je Vorschlag."""
MAX_PASSAGE_TRIES = 80
