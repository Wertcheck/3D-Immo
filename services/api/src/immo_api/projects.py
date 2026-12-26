"""Projekte."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, Response

from .access import Action, Scope, User, authorized
from .deletion import delete
from .idempotency import IdempotencyKey, attempt
from .limits import quota
from .schemas import NIL, Limit, NameIn, Page, Schema, page

router = APIRouter(prefix="/v1", tags=["projects"])


class Project(Schema):
    id: UUID
    organization_id: UUID
    name: str


async def _project(scope: Scope, project_id: UUID) -> Project:
    name = await scope.connection.fetchval(
        "SELECT name FROM immo.projects WHERE tenant_id = $1 AND id = $2", scope.tenant_id, project_id)
    return Project(id=project_id, organization_id=scope.tenant_id, name=name)


@router.post("/organizations/{organization_id}/projects", status_code=201)
async def create_project(organization_id: UUID, body: NameIn, request: Request, user_id: User,
                         idempotency_key: IdempotencyKey = None) -> Project:
    once = attempt(request, "projects", idempotency_key, organization_id, body)
    async with authorized(request, user_id, Action.WRITE_PROJECT, organization=organization_id) as scope:
        if known := await once.earlier(scope):
            return await _project(scope, known)
        await quota(scope.connection, "projects", request.app.state.settings.max_projects_per_organization,
                    "SELECT count(*) FROM immo.projects WHERE tenant_id = $1", scope.tenant_id)
        project_id = await scope.connection.fetchval(
            "INSERT INTO immo.projects (tenant_id, name) VALUES ($1, $2) RETURNING id", scope.tenant_id, body.name)
        await once.remember(scope, project_id)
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
        return await _project(scope, project_id)


@router.patch("/projects/{project_id}")
async def rename_project(project_id: UUID, body: NameIn, request: Request, user_id: User) -> Project:
    async with authorized(request, user_id, Action.WRITE_PROJECT, project=project_id) as scope:
        await scope.connection.execute(
            "UPDATE immo.projects SET name = $3 WHERE tenant_id = $1 AND id = $2",
            scope.tenant_id, project_id, body.name)
        return Project(id=project_id, organization_id=scope.tenant_id, name=body.name)


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(project_id: UUID, request: Request, user_id: User) -> Response:
    return await delete(request, user_id, "project", project_id)
