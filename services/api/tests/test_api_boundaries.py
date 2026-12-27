"""Importgrenzen der Pakete und der API-Module (SYSTEM_ARCHITECTURE.md, Backend-Module)."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api/src/immo_api"
#: Paket -> erlaubte eigene Pakete
PACKAGES = {
    "packages/building-model/src/immo_model": set[str](),
    "packages/geometry/src/immo_geometry": {"immo_model"},
    "packages/interior-engine/src/immo_interior": {"immo_model"},
    "services/workers/floorplan/src/immo_floorplan": {"immo_model"},
}
KERNEL = {"access", "auth", "config", "db", "deletion", "idempotency", "journal", "keyring", "limits", "migrate", "problems",
          "sandbox", "schemas", "sealing", "storage", "worker"}
#: Modul der Architektur -> Dateien, andere Module, eigene Pakete. `catalog` steckt noch in `designs`, `billing` fehlt.
MODULES: dict[str, tuple[set[str], set[str], set[str]]] = {
    "identity": ({"identity"}, set(), set()),
    "projects": ({"projects", "shares"}, {"interior"}, set()),
    "assets": ({"assets"}, set(), set()),
    "building": ({"building", "hints", "modeling"}, set(), {"immo_model"}),
    "reconstruction": ({"analyses", "jobs", "planbox", "proposing"}, {"building"}, {"immo_floorplan", "immo_model"}),
    "interior": ({"designs", "designing"}, {"building"}, {"immo_geometry", "immo_interior", "immo_model"}),
    "export": ({"export"}, set(), set()),
    "backup": ({"archive", "backup", "backups", "encryption", "restoring"}, {"building", "interior"}, set()),
}
ASSEMBLY = {"app", "main", "__init__"}


def _imports(path: Path) -> Iterator[tuple[str, str]]:
    """(Modul, Name); eigene Module relativ mit führendem Punkt."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from ((alias.name, "") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                name = "." * node.level + (node.module or "")
                yield (name + alias.name, "") if node.level and not node.module else (name, alias.name)


def _own(path: Path) -> set[str]:
    return {name.split(".")[0] for name, _ in _imports(path) if name.startswith("immo_")}


def test_packages_import_only_the_building_model() -> None:
    known = {p.parent.relative_to(ROOT).as_posix() for base in ("packages", "services")
             for p in (ROOT / base).rglob("src/*/__init__.py")}
    assert known == set(PACKAGES) | {"services/api/src/immo_api"}  # neue Pakete hier eintragen
    for package, allowed in PACKAGES.items():
        for path in (ROOT / package).rglob("*.py"):
            assert _own(path) <= allowed | {Path(package).name}, path


def test_api_modules_follow_the_architecture() -> None:
    owner = {file: module for module, (files, _, _) in MODULES.items() for file in files}
    assert {p.stem for p in API.glob("*.py")} == KERNEL | set(owner) | ASSEMBLY  # neue Dateien hier eintragen
    for path in API.glob("*.py"):
        used = {name.lstrip(".") for name, _ in _imports(path) if name.startswith(".")}
        if path.stem in ASSEMBLY:
            continue
        if path.stem in KERNEL:
            assert used <= KERNEL and not _own(path), path.stem
            continue
        files, others, packages = MODULES[owner[path.stem]]
        allowed = KERNEL | files | {f for other in others for f in MODULES[other][0]}
        assert used <= allowed, (path.stem, used - allowed)
        assert _own(path) <= packages, path.stem


def test_no_private_names_across_files() -> None:
    for path in API.glob("*.py"):
        private = [(module, name) for module, name in _imports(path)
                   if module.startswith((".", "immo_")) and name.startswith("_")]
        assert not private, (path.stem, private)
