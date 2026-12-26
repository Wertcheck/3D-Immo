# Lizenzregister

Pflege nach Skill `immo-dependency-license`. Stand 2026-12-25. **Keine Rechtsberatung.**

Belegstufe: **P** = Primärquelle gelesen, **S** = nur Suchtreffer oder Sekundärquelle, **U** = unbestätigt. Nicht erreichbar waren `huggingface.co`, `colmap.github.io`, `developers.google.com` und `eur-lex.europa.eu`; Modellkarten wurden deshalb nicht direkt gelesen.

Status: `erlaubt` · `Auflagen` · `nur Forschung` · `verboten` · `ungeklärt`. "Erlaubt" heißt: kein Ausschlussgrund gefunden, ob eingeführt, zeigen `pyproject.toml` und `apps/web/package.json`.

| Artefakt | Lizenz | Status im Produkt | Beleg | Quelle |
|---|---|---|---|---|
| COLMAP (Kern) | BSD-3 | Auflagen: ohne SiftGPU; CGAL-Anteile (Standard: an) abschalten oder prüfen | P / CGAL-Bedingungen U | github.com/colmap/colmap |
| SiftGPU (in COLMAP gebündelt) | Bildung, Forschung, Non-Profit | verboten | P | COLMAP `src/thirdparty/SiftGPU/LICENSE` |
| GLOMAP | in COLMAP aufgegangen (Repo archiviert 2026-03-09) | über COLMAP | P | github.com/colmap/glomap |
| AliceVision / Meshroom | MPL-2.0 | Auflagen (dateibezogenes Copyleft) | P | github.com/alicevision/Meshroom |
| OpenMVS | AGPL-3.0 | verboten ohne menschliche Entscheidung | P | github.com/cdcseacave/openMVS |
| VGGT-1B | Gewichte nichtkommerziell | nur Forschung | P (Repo) | github.com/facebookresearch/vggt |
| VGGT-1B-Commercial | eigene Lizenz, Militär ausgeschlossen, Antrag nötig | ungeklärt, bis Checkpoint-Lizenz gelesen | P (Repo), Checkpoint-Lizenz U | ebd. |
| DUSt3R / MASt3R | CC BY-NC-SA 4.0 | nur Forschung | P/S | github.com/naver/mast3r |
| MapAnything, Gewichte `-apache` | Apache-2.0 | erlaubt (nur diese Variante) | P | github.com/facebookresearch/map-anything |
| MapAnything, Standardgewichte | CC BY-NC | nur Forschung | P | ebd. |
| Depth Anything 3 Small/Base/Metric-L/Mono-L | Apache-2.0 | erlaubt | P | github.com/ByteDance-Seed/Depth-Anything-3 |
| Depth Anything 3 Large/Giant/Nested | CC BY-NC 4.0 | nur Forschung | P | ebd. |
| Depth Anything V2 Small | Apache-2.0 | erlaubt | P | github.com/DepthAnything/Depth-Anything-V2 |
| Apple Depth Pro | widersprüchliche Angaben | ungeklärt | P/S | github.com/apple/ml-depth-pro |
| SAM 2 | Apache-2.0 | erlaubt | P | github.com/facebookresearch/sam2 |
| SAM 3 | SAM License (Einsatzbeschränkungen) | Auflagen | P | github.com/facebookresearch/sam3 |
| Ultralytics YOLO | AGPL-3.0 oder Enterprise | verboten ohne Enterprise-Lizenz | P/S | ultralytics.com/license |
| gsplat | Apache-2.0 | erlaubt | P | github.com/nerfstudio-project/gsplat |
| Inria 3D Gaussian Splatting | nichtkommerziell | verboten | P | github.com/graphdeco-inria/gaussian-splatting |
| CubiCasa5K | CC BY-NC 4.0 | nur Forschung | P | github.com/CubiCasa/CubiCasa5k |
| RPLAN, Structured3D, FloorPlanCAD | forschungsgebunden bzw. NC | nur Forschung | S | arxiv.org/pdf/2407.15723, huggingface.co/datasets/3dlg-hcvc/structured3d-arch, floorplancad.github.io |
| ResPlan, MSD | CC BY 4.0 laut Paper | ungeklärt, Datenherkunft prüfen | S | arxiv.org/abs/2508.14006 |
| pypdfium2 | Apache-2.0 / BSD-3 | erlaubt (Notices mitliefern) | P | pypi.org/project/pypdfium2 |
| PyMuPDF | AGPL-3.0 oder kommerziell | verboten ohne Lizenzkauf | P | pypi.org/project/PyMuPDF |
| three.js | MIT | erlaubt | P | github.com/mrdoob/three.js |
| FFmpeg | LGPL-2.1+; mit `--enable-gpl` (z. B. x264, x265) GPL | Auflagen: nur LGPL-Build ohne `gpl`/`nonfree`; Codec-Patente H.264/HEVC **ungeklärt** | P (Paketdatei) / Patente U | `/usr/share/doc/ffmpeg/copyright` und `ffmpeg -L` (Ubuntu 24.04); ffmpeg.org war nicht erreichbar |
| PostGIS | GPL-2.0-or-later | Auflagen: als Dienst betreiben; Weitergabe (On-Prem) prüfen | P / Folgerung U | github.com/postgis/postgis |
| MinIO CE | AGPL-3.0, Repo archiviert 2026-04-25 | verboten (nicht gepflegt) | P | github.com/minio/minio |
| Redis ≥ 8 | RSALv2 / SSPLv1 / AGPLv3 | vermeiden | P | github.com/redis/redis |
| Valkey | BSD-3 | erlaubt | P | github.com/valkey-io/valkey |
| Pydantic 2.13.5 mit pydantic-core, annotated-types, typing-inspection | MIT | erlaubt | P (Paketmetadaten) | pypi.org/project/pydantic |
| typing-extensions 4.16 | PSF-2.0 | erlaubt | P (Paketmetadaten) | pypi.org/project/typing-extensions |
| pytest 9.1.1, mypy 2.3.1 samt MIT/BSD/Apache-Abhängigkeiten (nur Entwicklung) | MIT, BSD-2, Apache-2.0 | erlaubt | P (Paketmetadaten) | pypi.org |
| Hypothesis 6.178, pathspec 1.1 (nur Entwicklung) | MPL-2.0 | Auflagen: nicht ausliefern, Dateien nicht ändern | P (Paketmetadaten) | pypi.org |
| FastAPI 0.168 mit Starlette, Uvicorn, anyio, h11, click, idna, annotated-doc | MIT, BSD-3 | erlaubt | P (Paketmetadaten) | pypi.org/project/fastapi |
| asyncpg 0.32 | Apache-2.0 | erlaubt | P (Paketmetadaten) | pypi.org/project/asyncpg |
| PyJWT 2.15, cryptography 51 mit cffi, pycparser | MIT, Apache-2.0/BSD-3, MIT-0 | erlaubt | P (Paketmetadaten) | pypi.org |
| httpx 0.29, httpcore (Tests) | BSD-3 | erlaubt | P (Paketmetadaten) | pypi.org/project/httpx |
| certifi (Abhängigkeit von httpx) | MPL-2.0 | Auflagen: unverändert lassen | P (Paketmetadaten) | pypi.org/project/certifi |
| PostgreSQL 16 | PostgreSQL License | erlaubt | U (nicht nachgelesen) | postgresql.org |
| Pillow 13.0 | MIT-CMU | erlaubt | P (Paketmetadaten) | pypi.org/project/pillow |
| React 19.3, react-dom, Three.js 0.188, @react-three/fiber 9.8 | MIT | erlaubt | P (Registry-Metadaten) | registry.npmjs.org |
| Vite 8.4, @vitejs/plugin-react 6.4, Vitest 5.1 (nur Entwicklung) | MIT | erlaubt | P (Registry-Metadaten) | registry.npmjs.org |
| TypeScript 7.1, Playwright (nur Entwicklung) | Apache-2.0 | erlaubt | P (Registry-Metadaten) | registry.npmjs.org |
| Transitive npm-Pakete der Web-App (u. a. zustand, scheduler, its-fine, suspend-react, buffer) | MIT; ieee754 BSD-3-Clause | erlaubt | P (Lockfile) | `apps/web/package-lock.json` |
| Transitive npm-Pakete nur Entwicklung: lightningcss MPL-2.0; rapier3d-compat, detect-libc, expect-type und TypeScript-Pakete Apache-2.0; picocolors ISC, source-map-js BSD-3-Clause, übrige MIT | gemischt | erlaubt, nicht ausgeliefert | P (Lockfile) | `apps/web/package-lock.json` |
| Möbel-, Leuchten- und Materialkatalog `immo_interior` | LicenseRef-3D-Immo-Eigenerstellung | erlaubt (selbst erstellt, keine Fremdassets) | P | `packages/interior-engine/` |
| numpy 2.5 (nur Grundriss-Pipeline) | BSD-3-Clause, enthält 0BSD, MIT, Zlib, CC0-1.0 | erlaubt, Lizenztexte mitliefern | P (Paketmetadaten) | pypi.org/project/numpy |
| ruff 0.17 (nur Entwicklung) | MIT | erlaubt | P (Paketmetadaten) | pypi.org/project/ruff |
| pip-tools 7.7 (nur Entwicklung, erzeugt die Lockdatei) | BSD-3-Clause | erlaubt | P (Paketmetadaten) | pypi.org/project/pip-tools |
| opentelemetry-api 1.46 (Pflichtabhängigkeit von FastAPI) | Apache-2.0 | erlaubt | P (Paketmetadaten) | pypi.org/project/opentelemetry-api |
