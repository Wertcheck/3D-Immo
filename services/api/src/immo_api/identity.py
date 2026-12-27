"""Organisationen, Mitgliedschaften, Rollen."""

from __future__ import annotations

from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]
from fastapi import APIRouter, Request, Response

from .access import Action, Role, Scope, User, audit, authorized, hold_member
from .db import set_tenant, transaction
from .deletion import check_deletable, clear_shares, confirm_deletions, delete, end_shares, note
from .limits import quota
from .problems import Problem, not_found
from .schemas import NIL, Limit, NameIn, Page, Schema, page

router = APIRouter(prefix="/v1", tags=["identity"])


class Organization(Schema):
    id: UUID
    name: str
    role: Role


class Me(Schema):
    user_id: UUID
    organizations: list[Organization]


class Member(Schema):
    user_id: UUID
    role: Role


class RoleIn(Schema):
    role: Role


@router.get("/me")
async def me(request: Request, user_id: User) -> Me:
    organizations: list[Organization] = []
    async with transaction(request.app.state.pool, request.app.state.settings.acquire_timeout_s) as connection:
        for row in await connection.fetch("SELECT * FROM immo.my_memberships($1)", user_id):
            await set_tenant(connection, row["tenant_id"])
            name = await connection.fetchval(
                "SELECT name FROM immo.organizations WHERE tenant_id = $1", row["tenant_id"])
            organizations.append(Organization(id=row["tenant_id"], name=name, role=row["role"]))
    return Me(user_id=user_id, organizations=organizations)


@router.post("/organizations", status_code=201)
async def create_organization(body: NameIn, request: Request, user_id: User) -> Organization:
    tenant = uuid4()
    async with transaction(request.app.state.pool, request.app.state.settings.acquire_timeout_s) as connection:
        await quota(connection, "organizations", request.app.state.settings.max_organizations_per_user,
                    "SELECT immo.count_organizations($1)", user_id)
        await set_tenant(connection, tenant)
        await connection.execute(
            "INSERT INTO immo.organizations (tenant_id, name, created_by) VALUES ($1, $2, $3)",
            tenant, body.name, user_id)
        await connection.execute(
            "INSERT INTO immo.memberships (tenant_id, user_id, role) VALUES ($1, $2, 'owner')", tenant, user_id)
        await audit(Scope(connection, tenant, user_id, "owner"), "organization.created", tenant, "owner")
    return Organization(id=tenant, name=body.name, role="owner")


@router.get("/organizations/{organization_id}")
async def get_organization(organization_id: UUID, request: Request, user_id: User) -> Organization:
    async with authorized(request, user_id, Action.VIEW_ORGANIZATION, organization=organization_id) as scope:
        name = await scope.connection.fetchval(
            "SELECT name FROM immo.organizations WHERE tenant_id = $1", scope.tenant_id)
        return Organization.model_validate({"id": scope.tenant_id, "name": name, "role": scope.role})


@router.delete("/organizations/{organization_id}", status_code=204)
async def delete_organization(organization_id: UUID, request: Request, user_id: User) -> Response:
    """Entfernt alle Daten des Mandanten; Audit und Löschjournal bleiben."""
    return await delete(request, user_id, "organization", organization_id)


@router.get("/organizations/{organization_id}/members")
async def list_members(organization_id: UUID, request: Request, user_id: User,
                       limit: Limit = 50, cursor: UUID = NIL) -> Page[Member]:
    async with authorized(request, user_id, Action.MANAGE_MEMBERS, organization=organization_id) as scope:
        rows = await scope.connection.fetch(
            "SELECT user_id, role FROM immo.memberships WHERE tenant_id = $1 AND user_id > $2 "
            "ORDER BY user_id LIMIT $3", scope.tenant_id, cursor, limit + 1)
    return page([Member(user_id=r["user_id"], role=r["role"]) for r in rows], limit, "user_id")


async def _keep_one_owner(scope: Scope, member_id: UUID) -> None:
    other = await scope.connection.fetchval(
        "SELECT count(*) FROM immo.memberships WHERE tenant_id = $1 AND role = 'owner' AND user_id <> $2",
        scope.tenant_id, member_id)
    if not other:
        raise Problem(409, "Die Organisation braucht mindestens einen Owner")


@router.put("/organizations/{organization_id}/members/{member_id}")
async def put_member(organization_id: UUID, member_id: UUID, body: RoleIn,
                     request: Request, user_id: User) -> Member:
    check_deletable(request)
    async with authorized(request, user_id, Action.MANAGE_MEMBERS, organization=organization_id) as scope:
        await hold_member(scope, member_id)
        if body.role != "owner":
            await _keep_one_owner(scope, member_id)
        try:
            await scope.connection.execute(
                "INSERT INTO immo.memberships (tenant_id, user_id, role) VALUES ($1,$2,$3) "
                "ON CONFLICT (tenant_id, user_id) DO UPDATE SET role = excluded.role",
                scope.tenant_id, member_id, body.role)
        except asyncpg.ForeignKeyViolationError:
            raise not_found() from None
        await audit(scope, "member.set", member_id, body.role)
        await note(scope, "member", member_id, event="set", part=body.role)
        if body.role == "viewer":  # Q-17, vorläufig
            await end_shares(scope, "creator", member_id)
    await confirm_deletions(request)
    await clear_shares(request, organization_id)
    return Member(user_id=member_id, role=body.role)


@router.delete("/organizations/{organization_id}/members/{member_id}", status_code=204)
async def delete_member(organization_id: UUID, member_id: UUID, request: Request, user_id: User) -> Response:
    check_deletable(request)
    async with authorized(request, user_id, Action.MANAGE_MEMBERS, organization=organization_id) as scope:
        await hold_member(scope, member_id)
        await _keep_one_owner(scope, member_id)
        deleted = await scope.connection.fetchval(
            "DELETE FROM immo.memberships WHERE tenant_id = $1 AND user_id = $2 RETURNING user_id",
            scope.tenant_id, member_id)
        if deleted is None:
            raise not_found()
        await audit(scope, "member.removed", member_id, None)
        await note(scope, "member", member_id)
        await end_shares(scope, "creator", member_id)
    await confirm_deletions(request)
    await clear_shares(request, organization_id)
    return Response(status_code=204)
