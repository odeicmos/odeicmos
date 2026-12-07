"""Platform registry routes. Global mutations require verified platform-admin identity."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pymongo.errors import DuplicateKeyError

from odei_api.audit import append_audit_event
from odei_api.schemas import (
    TenantCreate, OrganizationCreate, FacilityCreate, RoleAssignmentCreate,
    RoleAssignmentRevoke,
)
from odei_api.security import Principal, require_platform_admin

router = APIRouter(prefix="/control-plane", tags=["control-plane"])


def _actor_id(principal: Principal) -> str:
    return f"{principal.issuer}|{principal.subject}"


def database(request: Request):
    db = getattr(request.app.state, "mongo_database", None)
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    return db


async def _insert_with_audit(request, collection: str, record: dict, *, actor: str,
                             action: str, resource_type: str, resource_id: str,
                             tenant_id: str):
    db = database(request)
    client = request.app.state.mongo_client
    async with await client.start_session() as session:
        async with session.start_transaction():
            await db[collection].insert_one(record, session=session)
            await append_audit_event(
                db, actor_id=actor, action=action, resource_type=resource_type,
                resource_id=resource_id, tenant_id=tenant_id, outcome="success",
                session=session,
            )


@router.post("/tenants", status_code=status.HTTP_201_CREATED)
async def create_tenant(payload: TenantCreate, request: Request,
                        principal: Principal = Depends(require_platform_admin)):
    now = datetime.now(timezone.utc)
    record = payload.model_dump() | {
        "status": "active", "created_at": now, "created_by_issuer": principal.issuer, "created_by_subject": principal.subject,
    }
    try:
        await _insert_with_audit(
            request, "tenants", record, actor=_actor_id(principal), action="tenant.create",
            resource_type="tenant", resource_id=payload.tenant_id, tenant_id=payload.tenant_id,
        )
    except DuplicateKeyError as exc:
        raise HTTPException(status_code=409, detail="Tenant already exists") from exc
    return {"tenant_id": payload.tenant_id, "status": "active"}


@router.post("/organizations", status_code=status.HTTP_201_CREATED)
async def create_organization(payload: OrganizationCreate, request: Request,
                             principal: Principal = Depends(require_platform_admin)):
    db = database(request)
    tenant = await db.tenants.find_one({"tenant_id": payload.tenant_id, "status": "active"})
    if not tenant:
        raise HTTPException(status_code=404, detail="Active tenant not found")
    now = datetime.now(timezone.utc)
    record = payload.model_dump() | {
        "status": "active", "created_at": now, "created_by_issuer": principal.issuer, "created_by_subject": principal.subject,
    }
    try:
        await _insert_with_audit(
            request, "organizations", record, actor=_actor_id(principal),
            action="organization.create", resource_type="organization",
            resource_id=payload.organization_id, tenant_id=payload.tenant_id,
        )
    except DuplicateKeyError as exc:
        raise HTTPException(status_code=409, detail="Organization already exists") from exc
    return {"organization_id": payload.organization_id, "status": "active"}


@router.post("/facilities", status_code=status.HTTP_201_CREATED)
async def create_facility(payload: FacilityCreate, request: Request,
                          principal: Principal = Depends(require_platform_admin)):
    db = database(request)
    org = await db.organizations.find_one({
        "tenant_id": payload.tenant_id,
        "organization_id": payload.organization_id,
        "status": "active",
    })
    if not org:
        raise HTTPException(status_code=404, detail="Active organization not found")
    now = datetime.now(timezone.utc)
    record = payload.model_dump() | {
        "status": "active", "created_at": now, "created_by_issuer": principal.issuer, "created_by_subject": principal.subject,
    }
    try:
        await _insert_with_audit(
            request, "facilities", record, actor=_actor_id(principal),
            action="facility.create", resource_type="facility",
            resource_id=payload.facility_id, tenant_id=payload.tenant_id,
        )
    except DuplicateKeyError as exc:
        raise HTTPException(status_code=409, detail="Facility already exists") from exc
    return {"facility_id": payload.facility_id, "status": "active"}


@router.post("/role-assignments", status_code=status.HTTP_201_CREATED)
async def create_role_assignment(
    payload: RoleAssignmentCreate, request: Request,
    principal: Principal = Depends(require_platform_admin),
):
    db = database(request)
    facility = await db.facilities.find_one({
        "tenant_id": payload.tenant_id,
        "facility_id": payload.facility_id,
        "status": "active",
    })
    if not facility:
        raise HTTPException(status_code=404, detail="Active facility not found")
    now = datetime.now(timezone.utc)
    record = payload.model_dump() | {
        "status": "active", "created_at": now, "created_by_issuer": principal.issuer, "created_by_subject": principal.subject,
    }
    try:
        await _insert_with_audit(
            request, "role_assignments", record, actor=_actor_id(principal),
            action="role_assignment.create", resource_type="role_assignment",
            resource_id=f"{payload.user_issuer}:{payload.user_id}:{payload.facility_id}:{payload.role}",
            tenant_id=payload.tenant_id,
        )
    except DuplicateKeyError as exc:
        raise HTTPException(status_code=409, detail="Role assignment already exists") from exc
    return {
        "status": "active", "role": payload.role, "facility_id": payload.facility_id,
        "effective_from": payload.effective_from, "effective_until": payload.effective_until,
    }


@router.post("/role-assignments/revoke")
async def revoke_role_assignment(
    payload: RoleAssignmentRevoke, request: Request,
    principal: Principal = Depends(require_platform_admin),
):
    db = database(request)
    now = datetime.now(timezone.utc)
    query = {
        "tenant_id": payload.tenant_id,
        "facility_id": payload.facility_id,
        "user_issuer": payload.user_issuer,
        "user_id": payload.user_id,
        "role": payload.role,
        "status": "active",
    }
    client = request.app.state.mongo_client
    async with await client.start_session() as session:
        async with session.start_transaction():
            assignment = await db.role_assignments.find_one(query, session=session)
            if assignment is None:
                raise HTTPException(status_code=404, detail="Active role assignment not found")
            result = await db.role_assignments.update_one(
                {**query, "_id": assignment["_id"]},
                {"$set": {
                    "status": "revoked", "revoked_at": now,
                    "revoked_by_issuer": principal.issuer, "revoked_by_subject": principal.subject, "revocation_reason": payload.reason,
                }},
                session=session,
            )
            if result.modified_count != 1:
                raise HTTPException(status_code=409, detail="Role assignment changed; retry")
            await append_audit_event(
                db, actor_id=_actor_id(principal), action="role_assignment.revoke",
                resource_type="role_assignment",
                resource_id=f"{payload.user_issuer}:{payload.user_id}:{payload.facility_id}:{payload.role}",
                tenant_id=payload.tenant_id, outcome="success", session=session,
            )
    return {"status": "revoked", "role": payload.role, "facility_id": payload.facility_id}
