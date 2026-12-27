# services/api

FastAPI als modularer Monolith (API-Kern, Einrichtung, Freigaben, Grundriss-Vorschläge).

- Besitzer: `immo-platform-engineer`
- Code: `src/immo_api/`, Migrationen: `migrations/`, Tests: `tests/`
- Stand: Entwicklungszwischenstand der Phasen 1 und 4. **Nicht freigegeben** für produktiven Betrieb. Vorschläge aus Grundrissen gibt es nur mit `IMMO_FLOORPLAN_PROPOSALS=1` (Standard aus).

## Umgesetzt

- `/v1`: eigene Identität (`/me`), Organisationen, Mitglieder und Rollen, Projekte, Gebäude, Revisionen, `POST /v1/buildings/{id}/operations` (atomar, veraltete `baseRevision` = 409 mit `currentRevision`; `author`, `userId`, `at` setzt der Server). Fehler nach RFC 9457, Cursor-Pagination. `GET /healthz` offen und ohne Angaben.
- `undo` und `restore` als neue Revision. Erneutes `undo` hebt das vorige auf; weiter zurück geht es mit `restore`. Geladen werden nur Kopf, Ziel und die seither geänderten Konfliktstände (`conflict_states`), nie der ganze Verlauf. `GET .../conflicts` liefert den letzten Stand aller Konflikte, auch der aus dem Modell ausgelagerten.
- **`Idempotency-Key`** (`idempotency.py`; optional, 16 bis 128 Zeichen `A-Za-z0-9_-`, z. B. eine UUID) beim Anlegen von Projekt, Gebäude, Datei, Variante und Freigabe. Eine Wiederholung liefert 201 mit dem schon Angelegten in seinem **aktuellen** Stand, bei Dateien mit neu signierter Adresse. Bei Freigaben ergibt sie 409 `share_already_created` mit `shareId`, weil es das Token nur einmal gibt. Anderer Inhalt: 422 `idempotency_key_reused`; Angelegtes inzwischen gelöscht: 409 `idempotency_target_deleted`. Gilt je Person und Organisation, mindestens 24 h. Höchstens 1000 gespeicherte Schlüssel je Person und Organisation, darüber 429 `idempotency_key_limit`: Stilles Anlegen ohne Merken könnte bei einer Wiederholung doppelt anlegen. Wiederholungen und Anfragen ohne Schlüssel gehen weiter. Gespeichert sind nur HMAC-Werte und die ID, keine Antwort, kein Name, kein Token. Rechte werden vor dem Schlüssel geprüft.
- Dateien (PNG, JPEG, PDF; Fotos nur PNG/JPEG): `POST /projects/{id}/assets` liefert eine HMAC-signierte Adresse für genau diesen Schlüssel, Typ, diese Grösse und Prüfsumme (5 Minuten). `PUT` dorthin legt das Objekt in die Quarantäne, `POST /assets/{id}/complete` prüft es. Erst `ready` ist abrufbar; eine Ablehnung (422) ist endgültig.
- Vorschau (PNG, längste Seite 2048 px, bei PDF nur Seite 1) für Owner und Editor, Original nur für Owner. Beides liefert die API selbst aus, `no-store` und protokolliert; es gibt keine Adresse auf Objekte zum Lesen. `info` nennt die Masse von Original und Vorschau für die Umrechnung.
- Das gespeicherte Original ist **nicht bytegleich** mit dem Upload: EXIF (ausser Lage und Brennweite), Standort, XMP, Kommentare und Anhängsel (z. B. eingebettetes Video) werden verlustfrei entfernt. `size` und `sha256` gelten danach für die gespeicherte Fassung. PDF-Metadaten und -Anhänge bleiben im Original.
- Löschen von Dateien, Gebäuden, Projekten und Organisationen (nur Owner) per Kaskade; Objekte werden sofort gelöscht. Was dabei scheitert, versucht der Aufräumlauf (alle 10 Minuten) frühestens nach 30 Minuten erneut, also meist nach 30 bis 40 Minuten; so lange könnte ein begonnener Upload noch schreiben. Dauerhaft nicht Löschbares hält die übrigen nicht auf und steht als Anzahl im Fehlerlog. Es bleiben Audit und Löschjournal (nur IDs, Person und Zeitpunkte).
- **Löschjournal, Backup, Wiederherstellung** ([BACKUP_RESTORE.md](../../docs/architecture/BACKUP_RESTORE.md)): Jede Löschung, auch von Bauteilen und Möbeln, steht zusätzlich in einer verketteten Datei ausserhalb der Datenbank, bevor die API sie bestätigt. Sonst 503 `journal_unavailable` (nichts gelöscht) oder `journal_pending` (gelöscht, Sicherung wird nachgeholt). Passen Datenbank und Journal nicht zusammen (503 `journal_mismatch`), startet die API nicht. Werkzeug: `python -m immo_api.backup`.
- **Verschlüsselung** ([ENCRYPTION.md](../../docs/architecture/ENCRYPTION.md)): Inhalte in Datenbank und Ablage mit AES-256-GCM, transparent für Abfragen (`sealing.py`); jede `bytea`-Spalte ist ein verschlüsselter Text. Neue Spalten mit Inhalten der Nutzer deshalb als `bytea` anlegen. Verändertes oder Unverschlüsseltes ergibt 500 `storage_damaged`. Schlüssel: `python -m immo_api.encryption`.
- `GET /organizations/{id}/export`: ZIP mit allen Daten des Mandanten, fortlaufend erzeugt, Rechteprüfung je Objekt. `missing.json` nennt verzeichnete, im Speicher fehlende Dateien.
- **Grundriss-Vorschläge** (`analyses.py`, `jobs.py`, `proposing.py`; Verfahren in `services/workers/floorplan`; Owner, Editor):
  - `POST /assets/{id}/analyses` (202) legt je Datei und Verfahrensversion höchstens einen Auftrag an; nur ein gescheiterter startet neu, unter derselben ID. `DELETE /analyses/{id}` (204) bricht einen wartenden oder laufenden ab oder verwirft das Ergebnis; danach lässt sich neu anfordern, unter neuer ID. Kontingent und Rang in der Warteschlange bleiben verbraucht, übernommene Etagen bleiben. `GET /analyses/{id}` und `GET /assets/{id}/analyses` liefern Status und Geometrie zur Anzeige im Koordinatensystem von `Asset.info`.
  - `POST /analyses/{id}/apply` `{buildingId, baseRevision, include?: {openings, rooms}}` übernimmt sie als **neue Etage ohne Massstab**. Es entstehen zwei Revisionen (Quelle, Vorschlag), bei schon angelegter Quelle eine. `conflictIds` nennt Rückfragen zu früher Gelöschtem, `rejected` nicht Übernommenes mit Grund. Mit `include` lassen sich Öffnungen oder Räume abwählen (Vorgabe: alles); für den Abgleich mit früher Gelöschtem zählen auch abgewählte.
  - `appliedLevelIds` (Antwort und Analyse) nennt die daraus angelegten Etagen, neueste zuerst, höchstens 100. Darunter können inzwischen gelöschte oder zurückgenommene sein: mit dem Modell abgleichen.
  - `uncheckedDeletions` nennt früher Gelöschtes, das sich nicht abgleichen liess. Kalibrieren (`CalibrateScale`) vergleicht erneut: Treffer werden Konflikte, bei denen `take_proposed` "bleibt gelöscht" bedeutet; was danach auf dieser Etage ungeklärt bleibt, steht in `uncheckedDeletions` der Antwort von `/operations`. `candidates` nennt je höchstens 5 neue Elemente, die es sein könnten; leer heisst unbekannt. `CalibrateScale` muss die einzige Operation der Anfrage sein (sonst 422).
  - **Hinweise** (`hints.py`): Dieselben Angaben bleiben beim Gebäude, gespeichert in der Transaktion der Revision. Damit sehen sie auch Kollegen und wer die Antwort verloren hat. `GET /buildings/{id}/hints` (Owner, Editor) liefert `{id, levelId, deletionId, elementType, deletedLevelId, candidates, createdAt}`, `DELETE .../hints/{hintId}` markiert als erledigt (204, protokolliert als `hint.settled`; ein späteres Kalibrieren kann es erneut nennen). Was gilt, folgt beim Lesen aus dem aktuellen Stand: nur vorhandene Etagen in ihrem jetzigen Massstabsstand, nur bestehende Löschvermerke, nur noch vorhandene Kandidaten. Kein Hinweis schliesst sich von selbst, weil seine Kandidaten gelöscht sind: Die Liste kann unvollständig sein, deshalb bleibt er mit kürzerer oder leerer Liste bis "erledigt". Kalibrieren löst die Hinweise der Etage ab, Undo macht die früheren wieder gültig.
  - Autor, Quelle, Methode, Massstabsstatus und Zeit setzt der Server. Operationen tragen `pipeline` und `service:floorplan`, die Revision die übernehmende Person und `analysis:<ID>`.
  - Die Datei steht als Quelle `asset:<Datei-ID>` im Modell; Clients können solche Quellen nicht selbst anlegen. Nach `DeleteSource` bekommt eine erneute Übernahme eine neue Kennung (`….2`).
  - `GET /features` meldet `floorplanProposals`. Ohne Schalter gibt es die übrigen Routen nicht (404).
- `DeleteSource` darf nur der Owner.
- **Varianten** (`designs.py`, `designing.py`; Logik in `packages/interior-engine`): anlegen, auflisten, lesen, prüfen, umbenennen, duplizieren, löschen, `POST /variants/{id}/operations` (atomar, veraltete `baseRevision` = 409). Autor und Gebäuderevision setzt der Server; mit `assistantProposal` gilt der Autor `assistant`, der Gesperrtes nicht anfassen darf. Gerechnet wird immer gegen den aktuellen Stand des Gebäudes; ist die Variante älter, meldet `report.stale` das, und Änderungen verlangen zuerst `RebaseVariant`. `suggest` ist regelbasiert, ändert nichts und sendet nichts nach aussen. `GET /catalog` für jede angemeldete Person.
- **Verlauf der Varianten** (ADR-0003): Jede Änderung ist eine unveränderliche Revision mit Person, Zeit und Autor (`user` oder `assistant`). `GET /variants/{id}/revisions` listet sie aufsteigend. `POST .../undo` und `.../restore` legen den früheren Stand als neue Revision an; erneutes `undo` hebt das vorige auf, weiter zurück geht es mit `restore`. Beruht der frühere Stand auf einem älteren Gebäude, meldet `report.stale` das. Der Name gehört nicht zum Verlauf: `PATCH /variants/{id}` erzeugt keine Revision, `undo` ändert ihn nicht. Verlauf zählt zum Speicherkontingent, steht im Datenexport und verschwindet nur mit der Variante. Für Varianten von vor Migration 0005 beginnt er mit dem damaligen Stand.
- **Exporte** (Owner, Editor; protokolliert): `plan.svg`, `plan.pdf`, `model.glb` (`?variant=`). Mit Revision, Massstabsstatus und Hinweis auf Unverbindlichkeit (im GLB unter `asset.extras`), ohne Element- und Quell-IDs. GLB ohne kalibrierten Massstab: 422 `not_calibrated`.
- **Freigabelinks** (`shares.py`; Owner, Editor): Die Dateien (Plan, 3D-Modell) werden beim Erstellen erzeugt und getrennt gespeichert; spätere Änderungen erscheinen nicht. Titel sind neutral („Grundriss 1"), ausser der Ersteller gibt je Eintrag `title` an; auch in der Datei steht dieser Titel statt des Gebäudenamens. Quelldateien lassen sich nicht auswählen. Token mit 256 Bit, nur einmal ausgegeben, gespeichert als SHA-256, den die App nicht lesen darf. Ablauf ist Pflicht. `GET /shared` und `/shared/objects/{id}` nehmen das Token nur im Header `X-Share-Token`; unbekannt, abgelaufen und widerrufen ergeben dieselbe 404. Alle Antworten unter `/shared` und die mit dem Token tragen `no-store`, `no-referrer` und `noindex`, auch Fehler; alle übrigen unter `/v1` `no-store`. Jeder Abruf wird mit der ID der Freigabe protokolliert, ohne Adresse des Abrufers.
- Eine Freigabe endet sofort, wenn sie widerrufen wird, ein enthaltenes Gebäude, eine Variante, das Projekt oder die Organisation gelöscht wird, oder ihr Ersteller Mitgliedschaft oder Recht verliert (vorläufig, Q-17). Sie lebt danach nicht wieder auf.
- **Löschen einer Datei beendet alle Freigaben des Projekts, `DeleteSource` alle des Gebäudes.** Das ist bewusst mehr als nötig, bis Modelle auf Dateien verweisen. Der Header `X-Ended-Shares` nennt die Zahl; Oberflächen sollten vorher warnen.
- Das Ende steht in `share_ends` und gilt mit dem Commit, ohne auf laufende Löschungen zu warten. Zeilen und Dateien werden danach getrennt entfernt (höchstens 5 s in der Anfrage, sonst im Aufräumlauf). Beginnt eine Löschung und scheitert, bleiben die Freigaben beendet. Während einer Löschung entstehen im Projekt keine neuen (409); was kurz davor noch entstand, endet vor dem Löschen der Zeilen.
- OIDC-Bearer-Prüfung: nur asymmetrische Schlüssel, `iss`/`aud`/`exp`/`iat`/`sub` Pflicht, Lebensdauer höchstens 1 h. Schlüssel als PEM-Dateien, per JWKS oder beides.
- **Schlüsselrotation** (`IMMO_OIDC_JWKS_URL`, nur https oder localhost): beliebig viele Schlüssel zugleich (genutzt werden die ersten 10 brauchbaren), alle 10 Minuten neu geladen. Passt kein bekannter Schlüssel zu einem Token, wird sofort geladen, höchstens alle 30 s. Umleitungen und Adressen aus Tokens (`jku`) werden nie verfolgt. Eine gültige Antwort ohne brauchbaren Schlüssel zieht alle geladenen sofort zurück (PEM-Dateien gelten weiter, sonst 503). Antwortet der Identity-Provider nicht, mit einem Fehler oder mit etwas anderem als einem JWKS, gelten die letzten Schlüssel höchstens 1 h ab dem letzten erfolgreichen Abruf, danach 503 (`IMMO_OIDC_JWKS_BRIDGE_S`, 900 bis 86400). So lange wirkt bei einem Ausfall auch ein zurückgezogener Schlüssel weiter. Ein neuer Schlüssel sollte einige Minuten vor dem ersten Token veröffentlicht sein.
- Rechtematrix serverseitig: Nichtmitglieder 404, fehlendes Recht 403. Viewer sehen nur Organisation und eigene Rolle; keine Projekte, Gebäude oder Modelle. Freigabelinks gelten unabhängig von einer Mitgliedschaft.
- PostgreSQL 16 mit erzwungener RLS (ADR-0009, dort noch „vorgeschlagen"); Start bricht ab, wenn die Datenbankrolle privilegiert oder Tabellenbesitzer ist. Revisionen und Konfliktstände sind für die App unveränderlich und verschwinden nur mit ihrem Gebäude.
- Audit für Organisationen, Rollen, Dateien (Anlage, Prüfung, Vorschau, Download), erledigte Hinweise, Export, Freigaben und Löschungen (nur anfügbar für die App).

## Prozesse

- **Modell** (`worker.py`, `modeling.py`, `designing.py`): Berechnungen laufen ausserhalb jeder Transaktion in eigenen Prozessen. Läuft das Zeitbudget ab, wird der Prozess beendet und ersetzt. Danach prüft eine zweite Transaktion Rechte, Basisrevision und Kontingente erneut. Eine zweite gleichzeitige Änderung derselben Person ergibt 429, Lesezugriffe warten. Modelle werden erst mit freiem Platz geladen.
- **Dateiprüfung** (`sandbox.py`): je Datei ein Prozess ohne Umgebungsvariablen, mit CPU-, Speicher-, Ausgabe- und Zeitlimit; die Datei wird erst geladen, wenn ein Prüfplatz frei ist. Eine seccomp-Positivliste sperrt Netz, Dateizugriff und Programmstart vor dem Parsen. Nur Linux auf x86_64 oder aarch64; sonst antwortet `complete` mit 503 und nichts wird freigegeben. PDFium nutzt deshalb nur eingebettete und eigene Ersatzschriften.
- **Analyse** (`jobs.py`, `planbox.py`): Warteschlange in der Tabelle `analyses`. Der Runner läuft in der API oder als eigener Prozess (`python -m immo_api.jobs`, dann `IMMO_ANALYSIS_WORKERS=0`). Er übernimmt einen Auftrag mit Lease (`SKIP LOCKED`), lädt erst dann die Datei und rechnet ohne offene Transaktion in derselben Sandbox; der Kindprozess kennt nur Suchpfad und Threadzahl. Stürzt Runner oder Kind ab, oder liefert das Kind etwas Unerwartetes, gibt es genau einen zweiten Versuch; eine Zeitüberschreitung ist endgültig. Das Recht der auftraggebenden Person gilt beim Laden und beim Speichern. Wer am längsten keine Analyse hatte, kommt zuerst; das steht bei der Person und überlebt jede Löschung. Wird die Datei oder die Analyse gelöscht, endet die Rechnung nach höchstens etwa 2 s. Das Ergebnis wird als `Analysis` geprüft; Texte gibt die API nur aus einer festen Liste weiter.
- **Übernahme** (`proposing.py`): eigener Prozess und eigene Plätze mit Zeitlimit; Rechte, Basisrevision und Datei werden danach erneut geprüft.
- **Kalibrieren**: ebenso, mit eigenen Plätzen neben der Übernahme. Kollegen werden nicht abgewiesen, sondern warten aufeinander; so belegt eine Organisation höchstens einen der zwei Plätze. Zwei Organisationen können beide belegen, bis zum Zeitlimit; weitere warten dann. Zusammen rechnen damit bis zu zwei Prozesse mehr als vorher.

## Grenzen und Kontingente

**Vorgabewerte, nicht bestätigt**; in `Settings` (`config.py`), noch nicht per Umgebungsvariable einstellbar.

| Grenze | Vorgabe |
|---|---|
| Rumpf / Operationen je Anfrage / Revisionsdokument | 1 MB / 100 / 5 MB |
| Datei / Pixel / Kantenlänge / PDF-Seiten | 40 MB / 50 MP / 20 000 px / 50 |
| Dateiprüfung: Zeit / CPU / Speicher / gleichzeitig | 20 s / 15 s / 1 GB / 2 |
| Zeitbudget je Anfrage / für Übertragung, Prüfung, Export, Freigabe / für Löschungen | 15 s / 15 min / 10 min |
| Wartende je Art von Rechenplatz | 16 (503) |
| Uploads gleichzeitig je Person / Organisation / insgesamt | 3 / 4 / 32 (429) |
| Zeit je Datei-Übertragung | 30 s + Grösse / 100 kB/s, höchstens 15 min |
| Warten auf eine Sperre | 5 s (503) |
| Warten auf Datenbankverbindung | 5 s (503) |
| Anfragen je Nutzer und Minute / gleichzeitig | 300 / 4 (429) |
| Modellprozesse / Berechnungen je Nutzer gleichzeitig | 2 / 1 (429) |
| Speicher je Organisation (Revisionen, Konfliktstände, Hinweise, Dateien, Vorschauen, Varianten samt Verlauf, Freigaben, Analysen) | 5 GB (403) |
| Angelegte Organisationen je Nutzer / Projekte je Organisation | 5 / 100 (403) |
| Gebäude und Dateien je Projekt / Revisionen je Gebäude | 20 und 200 / 1000 (403) |
| Analyse: Zeit / CPU / Speicher / gleichzeitig je Prozess | 60 s / 15 s / 1 GB / 1 |
| Analysen wartend oder laufend je Person / Organisation | 3 / 6 (429), davon laufend je 1 |
| Analysen in 24 h je Person / Organisation | 50 / 200 (429); Löschen setzt sie nicht zurück |
| Übernahme: Zeit / gleichzeitig / je Person und Organisation | 60 s (503) / 2 / 1 (429) |
| Kalibrieren: Zeit / gleichzeitig / je Person / je Organisation | 60 s (503) / 2 / 1 (429) / 1 (weitere warten) |
| Hinweise je Übernahme oder Kalibrieren | 5000 (Grenze der Löschvermerke im Modell) mit je 5 Kandidaten |
| Gespeicherte Idempotenzschlüssel je Person und Organisation | 1000 (429) |
| Konfliktstände, die Übernahme, Kalibrieren, `DeleteLevel` oder `SplitWall` laden | 10 MB (422) |
| Varianten je Gebäude / Grösse / Operationen je Anfrage | 20 / 1 MB / 200 |
| Revisionen je Variante | 1000 (403); weiter mit `duplicate` |
| Freigaben je Projekt / Ersteller / Organisation | 50 / 100 / 300 (403) |
| Dateien je Freigabe / Laufzeit | 10 / 30 Tage (vorläufig, Q-18) |
| Token-Abrufe je Absender und je Freigabe pro Minute | 120 (429) |
| Token-Abrufe gleichzeitig je Absender / Freigabe / Organisation / Konto, das die Organisation angelegt hat / insgesamt | 4 / 4 / 8 / 12 / 256 (429) |
| Abgelaufene Freigaben bleiben gelistet | 7 Tage |
| Verfall nicht abgeschlossener oder abgewiesener Uploads | 1 h |

Raten- und Parallelitätszähler gelten je Prozess. Die langen Zeitbudgets gelten erst nach der Anmeldung oder Signaturprüfung. Anfragen ohne gültiges Token sind nicht ratenbegrenzt, ausser bei Freigaben. Dort zählt die Absenderadresse. **Hinter einem Proxy** muss `--forwarded-allow-ips` dessen konkrete Adressen nennen, sonst teilen sich alle Empfänger ein Limit. `*` und Netze mit `/0` lehnt der Start ab, denn damit könnte jeder seine Adresse fälschen. Der Proxy muss `X-Forwarded-For` überschreiben, nicht ergänzen.

Um alle Plätze für Empfänger zu belegen, braucht es mindestens 22 Konten mit eigenen Organisationen; vorher genügten zwei. Gezählt wird das anlegende Konto, nicht jeder Owner: Wer fremde Konten zu Ownern macht, könnte sonst deren Plätze füllen. Die 32 Upload-Plätze reichen für elf Konten. Jeder Platz ist je Datei nur für die Zeit aus ihrer Grösse belegt.

Gemessen am 2026-12-25 lokal: Löschen einer Organisation mit 1000 Revisionen (5,1 GB) und 40 000 kleinen Objekten in 15 s; auf langsamerem Speicher nicht gemessen. Wenige Konten können die Rechen- und Prüfplätze weiterhin belegen, aber nur bis zum Zeitbudget je Anfrage und ohne Verbindungen oder Sperren zu halten; eine faire Warteschlange fehlt. Bei voller Auslastung kann eine zulässige, aber teure Änderung am Zeitbudget scheitern.

Sperrreihenfolge gegen Deadlocks: Mitgliedszeile, Mengen-Kontingent, Byte-Kontingent (`reserve_bytes`), dann Objektzeilen. Verwaltung und Löschung einer Organisation sperren sie zuerst mit `FOR NO KEY UPDATE`. Löschungen sperren zuerst ihr Projekt (Advisory, bis zum Ende). Rollenänderungen warten nur auf bereits laufende Transaktionen der Person (Advisory-Sperre vor der Mitgliedszeile, neue reihen sich dahinter ein). Löschungen prüfen das Recht zweimal in kurzen eigenen Transaktionen, laufen danach ohne Mitgliedssperre und je Projekt nacheinander. Nur die Löschung einer ganzen Organisation hält deren Verwaltung auf.

## Fehlt

- Ansehen einer früheren Revision einer Variante ohne sie wiederherzustellen.
- Freigegebene Pläne zeigen Raumnamen; die API warnt nicht, nur die Web-App weist darauf hin. Bilder (Ansichten) lassen sich noch nicht freigeben.
- Dauerhafte Sperren je Gebäude ohne Ausweg über die API: Über 10 MB Konfliktständen (auch gelöste zählen) weisen Übernahme, Kalibrieren, `DeleteLevel` und `SplitWall` mit 422 ab; nach 1000 Revisionen weist jede Änderung samt Undo mit 403 ab.
- S3-Adapter (Q-11). Der Dateisystem-Adapter setzt voraus, dass alle API-Prozesse dasselbe Verzeichnis sehen, und verschlüsselt jede Datei ([ENCRYPTION.md](../../docs/architecture/ENCRYPTION.md)).
- Aufbewahrung der Backups nach Tagen und Kopie an einen zweiten Ort.
- Vorschau weiterer PDF-Seiten, HEIC, Scans, Video. Auf das Löschen einer Datei folgt kein `DeleteSource`: Die Quelle bleibt im Modell `active`, ihre Datei-ID führt dann zu 404.
- Grundriss-Vorschläge: kein Etagenname (das Building Model kennt keinen), keine Auswahl einzelner Elemente (nur Öffnungen und Räume als Ganzes). Löcher in Räumen fehlen in der Anzeige. Ergebnisse älterer Verfahrensversionen brauchen eine Migration, falls sich `Analysis` ändert. Erkennungsgüte nur an synthetischen Plänen gemessen.
- Gemessen am 2026-12-25 lokal mit Gitterplänen: Übernahme von 149 / 662 / 1334 Elementen in 0,1 / 2,2 / 6,5 s, mit 30 früheren Löschungen 2,4 / 15 / 35 s, 662 mit 100 Löschungen 25 s. Eine Revision ist dabei 0,4 / 1,8 / 3,5 MB gross. Sehr grosse Pläne in oft bearbeiteten Gebäuden scheitern am Zeitlimit oder an 5 MB, ohne etwas zu ändern.
- Eine Analyse, die zweimal einen Neustart der API erlebt, gilt als gescheitert und muss neu angefordert werden.
- Bestätigung der Bildrechte beim Upload, Unkenntlichmachung (Q-22, Q-23).
- Konto-Löschung (die Zeile in `users` bleibt), Umbenennen von Organisationen und Gebäuden, Einladungen (Owner braucht die `userId` der Person aus `/v1/me`).
- Audit und Journal sind nicht im Export und haben weder Leseansicht noch Löschfrist; Anmeldungen und Modell-Lesezugriffe werden nicht protokolliert.
- Identity-Provider offen (Q-09); die Schlüsselrotation ist nur gegen einen Testserver geprüft.
- Worker-API über Netz (GPU), Idempotenzschlüssel für Organisationen und `duplicate`, clusterweite Ratenlimits, Traces/Metriken, Bereitschaftsprüfung mit Datenbank, Container.
- Typisierte Operationen im OpenAPI-Schema (`operations` ist dort eine Liste freier Objekte; gültige Formen: `immo_model.operations`). Das Schema wird nicht per HTTP ausgeliefert; eingecheckt ist `openapi.json`.

- Hinweise: Das Modell nennt höchstens 5 Kandidaten; es kann weitere geben. Übernahmen vor Migration 0006 haben keine gespeicherten Hinweise. Nicht mehr sichtbare bleiben wegen Undo gespeichert, bis das Gebäude gelöscht wird.

## Grenzen der Isolation

RLS schützt vor Fehlern in Abfragen, nicht vor einer kompromittierten App: Diese kann `app.tenant_id` und den Benutzer für die `SECURITY DEFINER`-Funktionen frei setzen. Migrationen, die bestehende Mandantendaten ändern, brauchen eigene Policies, weil `FORCE` auch den Besitzer bindet.

## Starten

Lokal: `python infra/dev/dev.py` (siehe `infra/README.md`). Von Hand, aus der Repository-Wurzel, mit Python ab 3.12, `pip install --require-hashes -r requirements.lock` und PostgreSQL 16:

```sh
export PYTHONPATH=packages/building-model/src:packages/geometry/src:packages/interior-engine/src:services/api/src:services/workers/floorplan/src
# einmalig als Administrator; Passwörter danach ausserhalb des Repositorys setzen
psql -d postgres -f services/api/migrations/bootstrap_roles.sql
createdb -O immo_owner immo
IMMO_MIGRATION_DATABASE_URL=postgresql://immo_owner@HOST/immo python -m immo_api.migrate
# Variablen: infra/env.example
uvicorn --factory immo_api.main:create
```

Das Zugriffslog von uvicorn wird ohne Query geschrieben (dort stünden Upload-Signaturen). Ein vorgeschalteter Proxy muss das ebenso tun.

## Prüfen

```sh
python -B -m pytest -p no:cacheprovider services/api/tests
python -m mypy -p immo_api
```

`openapi.json` ist der Vertrag für Web und Mobil. `test_api_contract.py` meldet jede Abweichung und nennt den Befehl zum Erneuern. `test_api_boundaries.py` prüft die Module aus `SYSTEM_ARCHITECTURE.md` und legt die erlaubten Richtungen fest; neue Dateien dort eintragen.

Die Tests starten einen eigenen Cluster in einem `mkdtemp`-Verzeichnis unter `/tmp` (nur Unix-Socket) und löschen ihn danach. PostgreSQL-Binärpfad: `IMMO_TEST_PG_BIN`. Als root läuft der Server als `nobody`.
