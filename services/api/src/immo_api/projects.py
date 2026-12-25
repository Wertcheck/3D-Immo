"""Projekte."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request

from .access import Action, User, authorized
from .limits import quota
from .schemas import NIL, Limit, NameIn, Page, Schema, page

router = APIRouter(prefix="/v1", tags=["projects"])


class Project(Schema):
    id: UUID
    organization_id: UUID
    name: str


@router.post("/organizations/{organization_id}/projects", status_code=201)
async def create_project(organization_id: UUID, body: NameIn, request: Request, user_id: User) -> Project:
    async with authorized(request, user_id, Action.WRITE_PROJECT, organization=organization_id) as scope:
        await quota(scope.connection, "projects", request.app.state.settings.max_projects_per_organization,
                    "SELECT count(*) FROM immo.projects WHERE tenant_id = $1", scope.tenant_id)
        project_id = await scope.connection.fetchval(
            "INSERT INTO immo.projects (tenant_id, name) VALUES ($1, $2) RETURNING id", scope.tenant_id, body.name)
    return Project(id=project_id, organization_id=organization_id, name=body.name)


@router.get("/organizations/{organization_id}/projects")
async def list_projects(organization_id: UUID, request: Request, user_id: User,
                        limit: Limit = 50, cursor: UUID = NIL) -> Page[Project]:
    async with authorized(request, user_id, Action.READ_CONTENT, organization=organization_id) as scope:
        rows = await scope.connection.fetch(
            "SELECT id, name FROM immo.projects WHERE tenant_id = $1 AND id > $2 ORDER BY id LIMIT $3",
            scope.tenant_id, cursor, limit + 1)
    return page([Project(id=r["id"], organization_id=organization_id, name=r["name"]) for r in rows], limit, "id")


@router.get("/projects/{project_id}")
async def get_project(project_id: UUID, request: Request, user_id: User) -> Project:
    async with authorized(request, user_id, Action.READ_CONTENT, project=project_id) as scope:
        name = await scope.connection.fetchval(
            "SELECT name FROM immo.projects WHERE tenant_id = $1 AND id = $2", scope.tenant_id, project_id)
        return Project(id=project_id, organization_id=scope.tenant_id, name=name)


@router.patch("/projects/{project_id}")
async def rename_project(project_id: UUID, body: NameIn, request: Request, user_id: User) -> Project:
    async with authorized(request, user_id, Action.WRITE_PROJECT, project=project_id) as scope:
        await scope.connection.execute(
            "UPDATE immo.projects SET name = $3 WHERE tenant_id = $1 AND id = $2",
            scope.tenant_id, project_id, body.name)
        return Project(id=project_id, organization_id=scope.tenant_id, name=body.name)
