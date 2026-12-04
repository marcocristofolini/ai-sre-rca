from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth import Principal, authorize_cluster, require_role
from app.operations import append_audit
from app.schemas import InvestigationFeedback, InvestigationFeedbackCreate

router = APIRouter(prefix="/api/v1/incidents", tags=["feedback"])


@router.get("/{incident_id}/feedback", response_model=list[InvestigationFeedback])
async def list_feedback(
    incident_id: str,
    request: Request,
    principal: Principal = Depends(require_role("viewer")),
):
    tenant_scope = None if principal.tenant_id == "*" else principal.tenant_id
    incident = await request.app.state.repo.get(incident_id, tenant_id=tenant_scope)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    authorize_cluster(principal, incident.incident.cluster)
    return await request.app.state.repo.list_investigation_feedback(
        incident_id=incident_id,
        tenant_id=incident.incident.tenant_id,
    )


@router.post("/{incident_id}/feedback", response_model=InvestigationFeedback)
async def submit_feedback(
    incident_id: str,
    payload: InvestigationFeedbackCreate,
    request: Request,
    principal: Principal = Depends(require_role("investigator")),
):
    tenant_scope = None if principal.tenant_id == "*" else principal.tenant_id
    incident = await request.app.state.repo.get(incident_id, tenant_id=tenant_scope)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    authorize_cluster(principal, incident.incident.cluster)

    saved = await request.app.state.repo.upsert_investigation_feedback(
        InvestigationFeedback(
            incident_id=incident_id,
            tenant_id=incident.incident.tenant_id,
            actor=principal.subject,
            verdict=payload.verdict,
            note=payload.note.strip(),
        )
    )
    await append_audit(
        request.app,
        tenant_id=incident.incident.tenant_id,
        actor=principal.subject,
        action="investigation.feedback_recorded",
        incident_id=incident_id,
        detail={"verdict": saved.verdict},
    )
    return saved
