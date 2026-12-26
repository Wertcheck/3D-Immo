# services/workers/floorplan

Grundriss (Vektor-PDF, sauberes PNG/JPEG) → **Vorschlag** aus `immo_model`-Operationen. Klassische Bildverarbeitung, kein Modell, keine Trainingsdaten, deterministisch.

- Besitzer: `immo-reconstruction-engineer`
- Code: `src/immo_floorplan/`, Bewertung: `bench/`, Tests: `tests/`
- Stand: Entwicklungszwischenstand. **Kein Go nach Roadmap Phase 0/2**: gemessen ist nur an synthetischen Plänen.
- Pakete: Pillow, pypdfium2, numpy (alle im Lizenzregister), `immo_model`

## Schnittstelle

| Funktion | Ergebnis |
|---|---|
| `analyze_pdf(bytes)` | `Analysis` der ersten Seite, Einheit `pt` |
| `analyze_image(bytes)` | `Analysis`, Einheit `px` (nach EXIF-Drehung) |
| `to_operations(analysis, building, level_id, source_id, *, at, base_revision)` | `tuple[Operation, ...]`, leer ohne erkannte Wand |

- `PlanRejected` (ein `ValueError`) ist die einzige vorgesehene Ausnahme; ihr Text ist für Nutzer bestimmt und enthält keine Planinhalte.
- `Analysis` ist ein strenges pydantic-Modell. `model_validate_json` prüft Verweise und Grenzen, taugt also als Vertrag mit einem nicht vertrauenswürdigen Kindprozess.
- `to_operations` legt immer eine **neue** Etage an. Der Vertrag des Building Models nimmt Vorschläge ohne Massstab nur so an. Gibt es `level_id` schon oder fehlt die Quelle, wird abgelehnt.
- Koordinaten im Modell: Zeicheneinheiten (10 je px, 20 je pt), Ursprung unten links, y nach oben, Schräglage herausgedreht (`positions`). Etage `uncalibrated`.
- Höhen, Brüstung, Raumname, Index und Höhenlage der Etage sind Annahmen: `default_assumption`, Konfidenz 0.
- `scale_hints` enthält Angaben wie `1:100` aus dem PDF-Text, nur als Zahl. Sie werden **nicht angewendet**; auch der Druckmassstab eines verkleinerten PDFs ist oft falsch. Masszahlen werden nicht gelesen.

## Verfahren

1. Bild auf höchstens 2400 px, PDF ohne Textobjekte gerendert; Schräglage bis 7° bestimmen und herausdrehen.
2. Wände sind Streifen zwischen paralleler Ober- und Unterkante: ausgefüllt oder umrandet (leer, schraffiert). Eine Zeichnung gilt als ausgefüllt **oder** umrandet, je nachdem, was überwiegt.
3. Lücken im Streifen: Längslinien = Fenster, Blatt und Viertelkreis = Tür, nichts = Durchgang.
4. Schräge Wände: Richtungen aus dem Rest per Hough-Abstimmung, dann wie 2.
5. Graph: Wände enden an jedem Abzweig, Räume sind die geschlossenen Flächen.

Alle Schwellen sind relativ zu Plangrösse oder Wanddicke (Konstanten in `strips.py`), eingestellt nur am Entwicklungssatz.

## Bewertung

```sh
export PYTHONPATH=src:bench:../../../packages/building-model/src
python bench/run.py dev 16        # Entwicklungssatz
python bench/run.py test 12       # Testsatz, nur messen
```

`bench/synth.py` erzeugt Pläne samt Wahrheit; Testsatz mit eigenen Seeds und sechs zusätzlichen Stilen (`x_…`), die nicht zur Einstellung dienten. Trefferdefinition nach Roadmap Phase 2 (`bench/metrics.py`).

Testsatz vom 2026-12-25, einmal gemessen, danach keine Änderung an Verfahren oder Schwellen. **Synthetisch**, 12 Pläne je Stil, 228 insgesamt:

| Stil | Wand-F1 | Öffnungs-F1 | Räume |
|---|---|---|---|
| voll | 0,994 | 0,997 | 0,99 |
| grau | 0,984 | 0,993 | 0,98 |
| hohl | 0,987 | 0,995 | 0,97 |
| schraffur | 0,986 | 0,984 | 0,89 |
| duenn | 0,957 | 0,989 | 0,93 |
| moebliert | 0,986 | 0,995 | 0,97 |
| hohl_moebliert | 0,972 | 0,973 | 0,98 |
| bemasst | 0,994 | 0,997 | 0,99 |
| schraeg | 0,960 | 0,988 | 0,93 |
| rauschen | 0,989 | 0,995 | 0,98 |
| jpeg | 1,000 | 1,000 | 1,00 |
| gedreht | 1,000 | 1,000 | 1,00 |
| **einlinie** (nicht unterstützt) | 0,000 | 0,000 | 0,00 |
| x_kreuzschraffur | 0,998 | 0,976 | 0,98 |
| x_klein | 0,972 | 0,977 | 1,00 |
| **x_schraeg_hohl** | 0,891 | 0,938 | 0,85 |
| **x_tuer_offen45** | 0,989 | 0,567 | 0,99 |
| **x_tuer_ohne_symbol** | 1,000 | 0,575 | 1,00 |
| **x_kombiniert** (hohl, Möbel, Masse, gedreht, starkes JPEG) | 0,586 | 0,717 | 0,51 |

| Gruppe | Pläne | Wand-F1 | Öffnungs-F1 |
|---|---|---|---|
| alle | 228 | 0,926 | 0,897 |
| Vektor-PDF ohne einlinie | 78 | 0,973 | 0,930 |
| Raster ohne einlinie | 138 | 0,944 | 0,921 |
| Stile aus der Entwicklung, ohne einlinie | 144 | 0,984 | 0,992 |
| zurückgehaltene Stile (`x_…`) | 72 | 0,895 | 0,789 |

- Die letzte Zeile sagt am meisten über unbekannte Pläne, und auch sie ist geschönt: Generator und Verfahren stammen vom selben Autor.
- Längenfehler im Median je Stil höchstens 0,14 %, p90 höchstens 0,8 %, bei `x_kombiniert` 4,4 %. Gemessen nur an **getroffenen** Wänden (Enden innerhalb 100 mm), mit Massstab aus der längsten zugeordneten Wand; das sagt nichts über verfehlte Wände.
- Die Konfidenz ist eine Heuristik und **nicht kalibriert**: in `x_kombiniert` und den Türstilen liegt sie zu hoch.
- Rechenzeit im Median 1,3 bis 1,6 s, höchstens 3,1 s CPU; Spitzenspeicher des Laufs samt Generator 369 MB.
- Unter der Sandbox (1 GB, 15 s CPU): 36-MP-Bilder bis 536 MB und 3,5 s; bösartige Raster und PDFs bis 8,3 s.

## Grenzen

- Nur die erste PDF-Seite, nur Wände mit zwei Kanten oder Füllung; Einlinienpläne ergeben meist nichts, gelegentlich Falsches.
- Eine Wandart je Plan. Gefüllte neben umrandeten Wänden: die seltenere Art fehlt.
- Umrandete Wände zusammen mit Möbeln, Massketten, Drehung und starker Kompression sind unzuverlässig: Möbelkanten werden zu Wänden.
- Türen nur mit Blatt und Viertelkreis bei 90°. Andere Türen erscheinen als Durchgang oder fehlen; Anschlag und Drehsinn werden nicht ausgegeben. Schiebe- und Doppeltüren sind nicht geprüft.
- Schräge Wände werden gelegentlich verfehlt, vor allem kurze, fast achsparallele (um 5°) und umrandete. Runde Wände, Stützen und Treppen gibt es nicht.
- Freistehende Wände und kleinere, nicht verbundene Gebäudeteile entfallen ohne Warnung.
- Kleiner Plan auf grossem Blatt: 2400 px gelten für die ganze Seite, feine Linien gehen verloren.
- Fotos, dunkle oder stark verzerrte Vorlagen sind nicht vorgesehen; überwiegend dunkle werden abgelehnt.
- Text in verschachtelten PDF-Formularen wird nicht entfernt und kann stören. Kein OCR.
- Nicht gemessen: echte Pläne, Nutzerkorrekturzeit, Kalibrierung der Konfidenz.
