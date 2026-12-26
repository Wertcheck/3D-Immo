# Bericht P4-001 (2026-12-25)

Umgesetzt (Autor: immo-geometry-engineer): `immo_geometry` mit Wandnetzen, GLB, SVG, PDF, Innenflächen. 63 Tests, vom Lead nachgefahren. Zusatz zum Vertrag: `plan_svg`/`plan_pdf` nehmen `revision=`. Näherungen: README des Pakets.


## Getrennte QA (2026-12-25, modellintern): PASS WITH FINDINGS
0 kritisch, 0 hoch. Mittel: Öffnungen nahe Knicken und Ecken schrumpfen oder fehlen ohne Hinweis; 7 von 12 Mutationen überlebten. Niedrig: Innenfläche bei kleinen Knicken bis 0,5 m² daneben oder 0, Gesamtmasse gedrehter Häuser irreführend, lange Raumnamen. Behebung beauftragt.

Nacharbeit übernommen (2026-12-25): Öffnungen an kleinen Knicken in voller Breite, Kürzungen werden gemeldet (`clipped_openings`, Stern im Plan), Raumflächen passen zum Netz. Rest: winzige Dreiecke bei übereinanderliegenden Wänden, spitze Ecken.
