"""Einrichtungs-Engine: Scene Graph, Katalog, Regeln, Solver, Vorschläge."""

from .catalog import CATALOG_VERSION, Catalog, CatalogItem, Material, catalog
from .model import (
    BesideAnchor, Budget, BudgetReport, CenterAnchor, FurnitureInstance, FurnitureParams, InteriorRejected,
    LightFixture, OnAnchor, Orphan, Pose, Report, RoomDesign, SurfaceOverride, SurfaceTarget, Variant, Violation,
    WallAnchor, dump, new_variant,
)
from .operations import (
    AddFurniture, AddLight, ClearSurface, LockFurniture, MoveFurniture, Operation, RebaseVariant, RemoveFurniture,
    RemoveLight, RotateFurniture, SetBudget, SetFurnitureParams, SetLight, SetSurface, apply, rebase,
)
from .resolve import Resolved, ResolvedInstance, resolve
from .rules import check
from .suggest import DesignProposal, DesignRequest, Planner, RulePlanner, Step, Wishes, suggest

__all__ = [
    "CATALOG_VERSION", "AddFurniture", "AddLight", "BesideAnchor", "Budget", "BudgetReport", "Catalog", "CatalogItem",
    "CenterAnchor", "ClearSurface", "DesignProposal", "DesignRequest", "FurnitureInstance", "FurnitureParams",
    "InteriorRejected", "LightFixture", "LockFurniture", "Material", "MoveFurniture", "OnAnchor", "Operation",
    "Orphan", "Planner", "Pose", "RebaseVariant", "RemoveFurniture", "RemoveLight", "Report", "Resolved",
    "ResolvedInstance", "RoomDesign", "RotateFurniture", "RulePlanner", "SetBudget", "SetFurnitureParams", "SetLight",
    "SetSurface", "Step", "SurfaceOverride", "SurfaceTarget", "Variant", "Violation", "WallAnchor", "Wishes", "apply",
    "catalog", "check", "dump", "new_variant", "rebase", "resolve", "suggest",
]
