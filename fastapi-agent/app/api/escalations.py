import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from app.models.schemas import (
    EscalationItem,
    EscalationListResponse,
    ResolveEscalationRequest,
    ResolveEscalationResponse,
)
from app.services.mcp_client import call_mcp_tool

logger = logging.getLogger("api.escalations")

router = APIRouter()


@router.get("/escalations", response_model=EscalationListResponse, tags=["Escalations"])
def list_escalations(status: Optional[str] = Query(default="all")) -> EscalationListResponse:
    """
    Retrieves human-in-the-loop escalation tickets for supervisor/underwriter review.
    Filter by status: 'all', 'pending', 'approved', or 'rejected'.
    """
    try:
        data = call_mcp_tool("list_escalations", {"status": status})
        items = []
        if isinstance(data, list):
            for row in data:
                items.append(EscalationItem(**row))
        return EscalationListResponse(escalations=items, count=len(items))
    except Exception as e:
        logger.error(f"Failed to fetch escalations: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to query escalations from core ledger: {str(e)}")


@router.post(
    "/escalations/{escalation_id}/resolve",
    response_model=ResolveEscalationResponse,
    tags=["Escalations"],
)
def resolve_escalation(
    escalation_id: str,
    payload: ResolveEscalationRequest,
) -> ResolveEscalationResponse:
    """
    Supervisory resolution endpoint:
    - Approves or rejects a pending human-in-the-loop escalation ticket.
    - If APPROVED, atomically executes the underlying policy action (fee waiver, credit limit, etc.).
    - Updates ticket status and records immutable audit log.
    """
    try:
        res = call_mcp_tool(
            "resolve_escalation",
            {
                "escalation_id": escalation_id,
                "action": payload.action,
                "reviewed_by": payload.reviewed_by,
                "notes": payload.notes,
            },
        )
        if not res or res.get("status") != "SUCCESS":
            err_msg = res.get("message") if isinstance(res, dict) else "MCP execution failed"
            raise HTTPException(status_code=400, detail=err_msg)

        return ResolveEscalationResponse(
            status="SUCCESS",
            escalation_id=res["escalation_id"],
            action=res["action"],
            reviewed_by=res.get("reviewed_by", payload.reviewed_by or "Supervisor"),
            notes=res.get("notes", payload.notes),
            resolved_at=res["resolved_at"],
            underlying_execution=res.get("underlying_execution"),
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to resolve escalation {escalation_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Database execution failed: {str(e)}")
