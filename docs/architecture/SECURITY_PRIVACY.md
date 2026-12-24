# Security und Datenschutz

Status: Zielvorgaben. Nichts davon ist implementiert. Keine Rechtsberatung; die rechtlichen Punkte brauchen juristische Prüfung.

## Schutzgüter

Fotos und Scans bewohnter Räume (Personen, Dokumente, Wertgegenstände), Adressen, Grundrisse (Einbruchsrisiko, Urheberrecht), Konten, Abrechnungsdaten.

## Bedrohungen und Maßnahmen

| ID | Bedrohung | Maßnahme | Nachweis |
|---|---|---|---|
| T-01 | Zugriff auf fremde Mandantendaten (IDOR) | Autorisierung je Objekt in der API **und** Postgres Row-Level Security; DB-Rolle ohne `BYPASSRLS` | Cross-Tenant-Tests je Endpunkt |
| T-02 | Bösartige Uploads (PDF, Bild, Archiv) | Typprüfung am Inhalt, Größen-/Pixellimits. Der Worker-Prozess lädt die Datei; das Parsen läuft in einer Sandbox ohne Netz und ohne Geheimnisse auf lokalen Kopien | Fuzz- und Grenzwerttests, Sandbox-Test |
| T-03 | Objekt-URLs werden weitergegeben | private Buckets, kurzlebige signierte URLs, Schlüssel je Mandant gepräfixt | Test auf anonymen Zugriff |
| T-04 | Worker kompromittiert | keine DB-Verbindung; nur interne Worker-API mit Identität je Queue-Typ, Job-Token und auf den Job begrenzten, kurzlebigen URLs | Test: Token eines Jobs erreicht keine anderen Daten |
| T-05 | Prompt Injection gegen den Design-Agenten | typisierte Werkzeuge, Rechte auf eine Variante begrenzt, Vorschlag braucht Nutzerbestätigung | adversariale Tests |
| T-06 | Lieferkette (Pakete, Modellgewichte) | Lockfiles, Prüfsummen für Gewichte, keine Pickle-Gewichte unbekannter Herkunft, Lizenz-Gate | CI-Prüfung |
| T-07 | Kostenmissbrauch (GPU, LLM) | Kontingente, Ratenlimits, Job-Timeouts | Lasttest |
| T-08 | Geheimnisse im Repository | Secret-Scan, `.env` ignoriert, Secret-Store | CI-Scan |
| T-09 | Weitergeleitete Freigabelinks (FR-31) | zufälliges Token ≥ 128 Bit, nur als Hash gespeichert, Pflichtablauf, Widerruf, nur Lesen der ausgewählten Inhalte eines Stands, Zugriffslog, `noindex`; kein Zugriff auf Original-Fotos, Original-Video-Upload oder Quellvideo (Regeln unter Freigaben) | Ablauf-, Widerrufs- und Negativtests |
| T-10 | Sitzungs- und Tokendiebstahl, CSRF | kurzlebige Token, `HttpOnly`/`Secure`/`SameSite`-Cookies im Web, CSRF-Schutz, enge CORS-Liste; mobil Keychain/Keystore | Security-Tests |
| T-11 | XSS über Namen, SVG, glTF | Ausgabekodierung, CSP, SVG-Uploads nicht ausliefern oder bereinigen, glTF ohne externe URIs | Tests mit Schadinhalten |
| T-12 | Missbrauch signierter Uploads | Schlüssel, Typ und Maximalgröße im signierten Auftrag, Quarantäne bis zur Prüfung | Grenzwerttests |
| T-13 | Mandantenvermischung durch Connection-Pooling | `FORCE ROW LEVEL SECURITY`, Mandantenkontext per `SET LOCAL` je Transaktion | Pool-Wiederverwendungstest |
| T-14 | Verlust von Datenträgern oder Geräten | Verschlüsselung at rest für DB, Storage, Backups; lokale Scans verschlüsselt und nach Upload gelöscht | Konfigurationsreview |
| T-15 | Unbemerkte Zugriffe | unveränderliches Audit-Log für Anmeldung, Freigabe, Export, Löschung, Support | Stichprobe |
| T-16 | Schadhafte Videodateien (Container, Codec, Parser-Lücken im Decoder) | Prüfung von Magic Bytes und Streams, Positivliste für Container und Codecs, nur ein Videostream, keine externen Referenzen oder Netzprotokolle im Decoder, Sandbox ohne Netz mit CPU-, Speicher-, Zeit- und Plattenlimit, gepflegte Decoder-Version | Fuzz- und Grenzwerttests |
| T-17 | Ressourcenerschöpfung (lange, hochauflösende oder manipulierte Videos) | Gesamtgröße und Teilezahl serverseitig beim Abschluss des Uploads geprüft, Grenzen vor und beim Dekodieren, Frame-Obergrenze, Kontingent je Mandant, Ablauf unvollständiger Teile | Lasttest |
| T-18 | Video zeigt Personen, Gesichter, Dokumente, Bildschirme oder enthält Gespräche und Standort | Nur die Videospur wird übernommen; Ton-, Daten-, Telemetrie-, Untertitelspuren und Metadaten werden verworfen. Einzige Ausnahme ist die Quarantäne (siehe Datenfluss). Keyframes, die als Beleg bleiben, werden bei Erzeugung unkenntlich gemacht; Aufnahmehinweis | Upload-, Spuren-, Lösch- und Freigabetest |

## Authentifizierung und Mandanten

- OIDC gegen einen Identity-Provider (Auswahl offen, Q-09); kein eigenes Passwortsystem.
- Organisation = Mandant; jede Zeile mit `tenant_id`. Rollen: Owner, Editor, Viewer. Plattform-Support nur mit protokolliertem, befristetem Zugriff.
- Siehe [ADR-0009](../adr/0009-multi-tenancy.md).

## Freigaben

**Begriffe:** *Original-Video-Upload* (mit Ton und Standort, nur Quarantäne), *bereinigtes Quellvideo* (nur Videospur, Projektquelle), *abgeleitete Inhalte* (3D-Modell, Besichtigung, Renderings, Grundrisse).

1. Ein Freigabelink enthält nur eine **ausdrückliche Positivliste** abgeleiteter Inhalte, die ein dazu berechtigtes Projektmitglied ausgewählt hat; Erstellen und Widerrufen nur Owner und Editor, nie Viewer (Vorschlag). Neue Inhalte kommen nicht automatisch hinzu.
2. Original-Video-Upload, Quellvideo, Frames, Keyframes, Punktwolken, Original-Fotos und hochgeladene Original-Grundrisse oder Scans sind nie Teil eines Freigabelinks. Der Original-Video-Upload ist überhaupt nicht freigebbar.
3. Das bereinigte Quellvideo wird nur in einem **separaten Vorgang** freigegeben (FR-46): eigene Bestätigung mit Hinweis auf sichtbare Personen und Dokumente, Berechtigung nur für die Rolle Owner (Vorschlag), eigenes Token mit den Schutzmaßnahmen aus T-09 (≥ 128 Bit, nur Hash, Zugriffslog, `noindex`), Pflichtablauf mit begrenzter Höchstlaufzeit (Wert offen, vor FR-46 festzulegen), Widerruf, Audit-Log. Die Unkenntlichmachung vor Freigabe gilt auch hier; ist sie nicht sicher erfolgt, wird nicht freigegeben.
4. Jeder Abruf prüft serverseitig Token, Ablauf, Widerruf, Mandant und Zugehörigkeit zur Positivliste. Signierte Objekt-URLs gelten nur für das einzelne Objekt und höchstens 5 Minuten (Vorschlag); damit wirkt ein Widerruf spätestens danach. Bereits Heruntergeladenes lässt sich nicht zurückholen.
5. Keine indirekten Wege: Quellen und abgeleitete Inhalte liegen unter getrennten Speicherpräfixen; keine Präfix- oder Ordnerfreigaben. Objektschlüssel, die in URLs sichtbar werden, sind zufällig und ohne Quell- oder Aufnahmebezug. Freigegebene Inhalte und ihre Metadaten enthalten keine Quell-IDs, Zeitbereiche, Speicherpfade, Quell-URLs oder Aufnahmedaten. Aus Fotos oder Video gewonnene Texturen und Bilder werden vor der Freigabe wie oben unkenntlich gemacht.

## Datenfluss und Fristen

Fristen sind Vorschläge und juristisch zu bestätigen.

| Datenklasse | Empfänger | Aufbewahrung |
|---|---|---|
| Original-Uploads und Scans | Storage, CPU-/GPU-Worker | bis Nutzer oder Konto löscht |
| Originalvideo (mit Ton und Standort) | nur Quarantäne und CPU-Worker | ohne Backups, Versionierung und Replikation; automatisch gelöscht nach Bereinigung, Ablehnung oder Fehlschlag, spätestens nach 24 h, auch unvollständige Upload-Teile |
| Bereinigtes Quellvideo (nur Videospur) | Storage, Worker | als Quelle des Projekts, bis Nutzer oder Konto löscht; danach bleibt die Herkunftsangabe als `gelöschte Quelle` sichtbar |
| Keyframes, Punktwolken aus Video | Worker, Storage | wie Derivate, außer als Beleg im Projekt |
| Derivate, Zwischenstände | Worker, Storage | 30 Tage nach Jobende, sofern nicht Teil des Projekts |
| Bilder und Raumdaten an LLM/Bild-KI | externer Anbieter | nur nach Minimierung und Unkenntlichmachung **vor dem Versand**; keine Speicherung beim Anbieter vereinbaren |
| Konto- und Abrechnungsdaten | Backend, Zahlungsanbieter | gesetzliche Fristen |
| Logs, Audit | Monitoring | 30 Tage bzw. 1 Jahr |
| Backups | Storage | 35 Tage rollierend |

Die Unkenntlichmachung läuft als eigener Schritt in einem CPU-Worker innerhalb der eigenen Infrastruktur, bevor ein Bild an externe Anbieter geht. Schlägt er fehl oder ist er unsicher, wird nicht gesendet. Seine Güte ist noch nicht evaluiert.

## Datenschutz

- EU-Datenhaltung. Auftragsverarbeiter (Cloud, LLM, Bild-KI) mit AVV; kein Training auf Kundendaten ohne ausdrückliche Einwilligung.
- EXIF-GPS beim Upload entfernen oder nur nach Einwilligung als Georeferenz übernehmen.
- Erkennung und Unkenntlichmachung von Gesichtern und lesbaren Dokumenten vor Freigabe (Zielvorgabe; Güte zu evaluieren).
- Löschung entfernt Originale, Derivate, Caches; Backups laufen nach definierter Frist aus.
- Nutzer bestätigt, die Rechte an Grundriss und Fotos zu besitzen.
- Kennzeichnung KI-generierter Bilder. Art. 50 der EU-KI-Verordnung gilt nach Sekundärquellen seit dem 2026-08-02, ein neues Produkt muss also ab Start konform sein (EUR-Lex war bei der Prüfung nicht erreichbar). Umfang sowie Lauterkeitsrecht bei Immobilienwerbung juristisch klären (Q-10).
- Abgebildete Dritte (Bewohner, Mieter): Rechtsgrundlage und Informationspflichten juristisch klären; Aufnahmehinweis in der App.
- Konto- und Mandantenlöschung sowie Datenexport als Funktionen (ab Phase 1).
- Drittlandtransfer nur mit geprüfter Grundlage; Verfahren für Datenschutzvorfälle mit 72-Stunden-Meldefrist vor dem ersten externen Nutzer.
- Vor Produktivbetrieb: Verarbeitungsverzeichnis, ggf. Datenschutz-Folgenabschätzung.

## Security-Veto

Der `security-reviewer` kann eine Freigabe blockieren. Regeln: [ORCHESTRATION_GOVERNANCE.md](../agentic/ORCHESTRATION_GOVERNANCE.md).
