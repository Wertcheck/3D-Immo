# QA-Strategie

## Testebenen

| Ebene | Gegenstand | Verantwortlich |
|---|---|---|
| Unit und Property | Geometrie, Operationen, Regeln | Autor |
| Vertrag | OpenAPI, Modellschema, Capture-Format | Autor, geprüft durch QA |
| Integration | API mit echter PostgreSQL und S3-Testdienst | platform, QA |
| Isolation | Cross-Tenant je Endpunkt | QA |
| E2E | Kernpfade im Browser, Desktop und 360 px | QA |
| Visuell | 3D- und 2D-Referenzansichten | web, QA |
| Evaluierung | Rekonstruktion und KI auf getrennten Testsets | reconstruction, interior; QA prüft Protokoll |
| Performance und Last | NFR-02, NFR-03 | QA |
| Video | Formatgrenzen, defekte Dateien, Tonspur und Standort entfernt, Benchmark-Protokoll | reconstruction; QA und security-reviewer prüfen |
| Sicherheit | Upload-Fuzzing, Prompt-Injection, Abhängigkeiten | security-reviewer prüft, QA automatisiert |

## Regeln

- Abnahmekriterien stehen vor der Implementierung.
- Kein Überspringen oder Lockern von Tests, um grün zu werden.
- Nichtdeterministische Verfahren: Schwellen auf Mengen statt Einzelbeispielen, Versionen fixiert.
- Nicht ausführbare Prüfungen (GPU, Gerät) werden als `nicht geprüft` berichtet.

## Heute ausführbar

`python3 tests/guard/test_isolation_guard.py` testet den Guard und den registrierten Hook-Befehl. `python3 tools/check_foundation.py` führt ihn mit aus und prüft Agenten, Skills, Zuordnungen, Links, Isolation und den Guard. Produkttests gibt es noch nicht, weil es keinen Produktcode gibt.
