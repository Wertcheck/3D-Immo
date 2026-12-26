"""Zentrale Toleranzen. Keine weiteren Epsilons an anderer Stelle."""

#: Ein Knoten gilt als auf einer Wandachse liegend (Raumbegrenzung an T-Stössen).
NODE_SNAP_MM = 5
#: sin²(0,5°) * 1_000_000, für die Parallelitätsprüfung ganzzahlig.
PARALLEL_SIN2_PPM = 76
#: Gleiche Stelle: neues Element und Sichtung eines Löschvermerks.
DELETION_MATCH_MM = 500
# Wiedererkennung (ADR-0014). Startwerte, nicht an echten Läufen kalibriert.
#: Freistehendes Element gleicher Form gilt bis hierhin als möglicherweise verschoben.
MOVED_MM = 2000
#: Gleiche Form: grösserer der beiden Werte.
SHAPE_MM = 100
SHAPE_PERCENT = 10
#: Abweichung eines Nachbarknotens nach dem Ausrichten; ohne Massstab in Prozent des Abstands.
SURROUNDINGS_MM = 200
SURROUNDINGS_PERCENT = 6
#: So viel Prozent der bekannten Umgebung müssen übereinstimmen.
SURROUNDINGS_SHARE = 50
#: Näher beieinander liegende Knoten zählen als ein Knoten.
SAME_POINT_MM = 50
AROUND_STORED = 8
AROUND_COMPARED = 16
#: Längste Aussenkanten je Fläche, auf denen eine Wand oder Öffnung erkannt werden kann.
EDGES_STORED = 8
MAX_SIGHTINGS = 8
# Ausrichtung eines ganzen Laufs ohne gemeinsamen Massstab (alignment.py), Knoten und Prozent der kleineren Seite.
ALIGN_MIN = 4
ALIGN_PERCENT = 60
#: Ab so vielen vergleichbaren Öffnungen müssen auch deren Lagen im selben Anteil stimmen.
ALIGN_OPENINGS = 3
#: Ohne genug vergleichbare Öffnungen müssen so viele Knoten passen.
ALIGN_ALONE_PERCENT = 80
#: Ab hier gilt auch, was der Lauf dort nicht zeigt, als geprüft.
ALIGN_SURE_MIN = 8
ALIGN_SURE_PERCENT = 70
#: Angenommene Grössen, wenn auch die bestehende Etage keinen Massstab hat; nur für Toleranzen, nie für Masse.
USUAL_OPENING_MM = 900
USUAL_WALL_MM = 3500
#: Startwert der Messtoleranz.
MEASUREMENT_TOLERANCE_MM = 10
#: Grösster Betrag einer Koordinate oder Länge.
MAX_MM = 10_000_000

# Harte Obergrenzen. Grosszügig für Wohngebäude, begrenzen den Aufwand jeder Prüfung.
MAX_LEVELS = 20
MAX_NODES_PER_LEVEL = 1000
MAX_WALLS_PER_LEVEL = 1000
MAX_OPENINGS_PER_LEVEL = 500
MAX_SPACES_PER_LEVEL = 100
MAX_SLABS_PER_LEVEL = 20
MAX_STAIRS_PER_LEVEL = 20
MAX_FIXED_PER_LEVEL = 200
MAX_MEASUREMENTS_PER_LEVEL = 500
MAX_MATERIALS_PER_LEVEL = 500
MAX_ELEMENTS = 5000
"""Elemente aller Etagen zusammen."""
MAX_RINGS = 16
MAX_RING_POINTS = 200
MAX_LEVEL_POINTS = 600
"""Begrenzungsabschnitte plus Umrisspunkte je Etage, auch nach Ableitung der T-Knoten."""
MAX_BUILDING_POINTS = 3000
MAX_WALL_JOINTS = 64
"""Von Raumbegrenzungen benutzte Knoten je Wand."""
MAX_TEXT = 200
MAX_TOLERANCE_MM = 100
MAX_SOURCES = 500
MAX_DELETIONS = 5000
MAX_DELETION_POINTS = 80_000
MAX_CONFLICTS = 1000
"""Nur im aktuellen Stand; weitere stehen vollständig in der Revision (`Revision.conflicts`)."""
MAX_CONFLICT_POINTS = 3000
MAX_PROPOSAL_POINTS = 10_000
"""Umriss- und Begrenzungspunkte je Vorschlag, ebenso die aller seiner Konflikte zusammen."""
MAX_ACCEPT_PASSES = 6
MAX_COMPARISONS = 40_000_000
"""Aufwand der Wiedererkennung je Vorschlag, gezählt in verglichenen Knotenpaaren. Darüber wird abgewiesen, nie ungeprüft übernommen."""
RECHECK_COMPARISONS = 8_000_000
"""Derselbe Aufwand für die Nachprüfung beim Kalibrieren. Darüber wird das Ungeprüfte genannt; kalibriert wird immer."""
MAX_CANDIDATES = 5
"""Mögliche Fundstellen je Hinweis."""
MAX_RETIRED_IDS = 20_000
"""Im Klartext; darüber werden sie zu Prüfsummen verdichtet, die Sperre bleibt."""
RETIRED_BYTES = 5
"""Je Prüfsumme. Eine fremde ID gilt am Limit mit Wahrscheinlichkeit 2 zu 10 Millionen fälschlich als entfernt."""
MAX_RETIRED_HASHES = 200_000
MAX_PROPOSAL_OPERATIONS = 2000
