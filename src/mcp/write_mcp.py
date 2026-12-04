from __future__ import annotations

import datetime as dt
import uuid
import logging
import os


from sqlalchemy import text
from fastmcp import FastMCP
from contextlib import contextmanager

from data.connection import SessionLocal
from src.dependencies import get_retrieval_service, get_answer_service, get_complaint_note_service, get_complaint_service, get_customer_service, get_embedding_service, get_recommendation_service, get_review_decision_service, get_review_request_service, get_transaction_service, get_fee_service, get_audit_log_service, get_account_service, get_ingestion_service
from src.models.models import AuditLog, ApprovalStatus, Recommendation, ComplaintNote, ComplaintStatus, ComplaintStatusHistory, Complaint, ReviewDecision, ReviewRequest
from pydantic import BaseModel 
from src.mcp.mcp_schemas import (
    PolicyFilters,
    CustomerOutput,
    AccountOutput,
    ComplaintOutput,
    ComplaintStatusHistoryOutput,
    TransactionOutput,
    FeeOutput,
    PolicyEvidenceOutput,
    ToolError,
    ToolResponse,
    ComplaintStatusOutput,
    CloseComplaintOutput,
    RecommendationOutput
)


logger = logging.getLogger(__name__)
mcp = FastMCP("InvestigationTools")

# CONTEXT MANAGER
@contextmanager
def get_tool_db():
    db = SessionLocal()

    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

# AUTH AGENT_ID HELPER
def get_authenticated_agent():
    user_id = os.environ.get("AGENT_USER_ID")
    role = os.environ.get("AGENT_ROLE")

    if not user_id or not role:
        raise PermissionError("Authenticated agent identity is missing.")

    return {
        "user_id": user_id,
        "role": role
    }

# RESPONSE HELPERS
def success(data):
    if isinstance(data, BaseModel):
        data = data.model_dump(mode="json")
    elif isinstance(data, list):
        data = [
            item.model_dump(mode="json")
            if isinstance(item, BaseModel)
            else item 
            for item in data
        ]
    return ToolResponse(
        success = True,
        data = data
    ).model_dump(mode="json")

def error(code, message):
    return ToolResponse(
        success = False,
        error = ToolError (
            code = code,
            message = message
        )
    ).model_dump(mode="json")

@mcp.tool()
def create_recommendation(investigation_id: str, recommendation_text: str, confidence_score: float):
    """
    Creates a recommendation in the database.

    Use when making a recommendation on how to resolve a complaint.
    Confidence score should come directly from the supporting documents used to make the decision.

    Args:
        investigation_id, recommendation_text, confidence_score

    Returns:
        recommendation_id
    """
    try:
        if not 0 <= confidence_score <= 1:
            return error(
                "invalid_confidence",
                "Confidence score must be between 0 and 1."
            )
        
        with get_tool_db() as db:
            recommendation = Recommendation(
                recommendation_id=str(uuid.uuid4()),
                investigation_id=investigation_id,
                recommendation_text=recommendation_text,
                confidence_score=confidence_score
            )

            db.add(recommendation)
            db.flush()

            result = RecommendationOutput(
                recommendation_id = recommendation.recommendation_id
            )

            db.commit()
            return success(result)

    except Exception:
        logger.exception("Failed to create recommendation.")
        return error("internal_error", "Unable to create recommendation.")

# outputs note ID/audit event
# Parameterized, no secrets
# Analyst, Supervisor
@mcp.tool()
def create_case_note(complaint_id: str,note: str,evidence_refs: list[str]):
    """
    Creates a case note.

    Use whenever notes need to be taken on a given complaint.

    Args:
        complaint_id, note, evidence_refs

    Returns:
        note_id, audit_event_id
    """
    try:
        with get_tool_db() as db:
            complaint_service = get_complaint_service()

            complaint = complaint_service.get_by_id(
                db,
                complaint_id
            )

            if not complaint:
                return error(
                    "not_found",
                    "Complaint not found."
                )

            note_entry = ComplaintNote(
                note_id=str(uuid.uuid4()),
                complaint_id=complaint_id,
                note_text=note,
                evidence_refs=evidence_refs,
                created_at=dt.datetime.now(dt.timezone.utc)
            )

            db.add(note_entry)
            db.flush()

            audit_log = AuditLog(
                entity_name="COMPLAINT_NOTE",
                entity_id=note_entry.note_id,
                action_type="CREATE",
                performed_by=complaint.assigned_analyst_id,
                event_timestamp=dt.datetime.now(dt.timezone.utc),
                details=f"Created case note for complaint {complaint_id}"
            )

            db.add(audit_log)
            db.flush()
            db.commit()

            return success({
                "note_id": note_entry.note_id,
                "audit_event_id": audit_log.audit_id
            })

    except Exception as exc:
        logger.exception("Failed to create case note.")
        print(type(exc).__name__)
        print(str(exc))
        
        return error(
            "internal_error",
            f"Unable to create case note: {type(exc).__name__}: {exc}"
        )

# Outputs approval request ID/status
# Case-specific; BR-029
# Analyst
@mcp.tool()
def request_approval(complaint_id: str,recommendation_id: str,reviewer_id: str):
    """
    Creates an approval request in the database.

    Use when a recommendation needs to be forwarded to supervisors for review.

    Args: 
        complaint_id, recommendation_id, reviewer_id

    Returns:
        Approval request ID and status
    """
    try:
        with get_tool_db() as db:

            complaint_service = get_complaint_service()

            complaint = complaint_service.get_by_id(
                db,
                complaint_id
            )

            if not complaint:
                return error(
                    "not_found",
                    "Complaint not found."
                )

            request = ReviewRequest(
                review_request_id=str(uuid.uuid4()),
                complaint_id=complaint_id,
                recommendation_id=recommendation_id,
                reviewer_id=reviewer_id,
                requested_at=dt.datetime.now(dt.timezone.utc),
                status = ApprovalStatus.PENDING
            )

            db.add(request)
            db.flush()

            logger.info("Review request inserted successfully.")

            audit_log = AuditLog(
                entity_name="REVIEW_REQUEST",
                entity_id=request.review_request_id,
                action_type="CREATE",
                performed_by=complaint.assigned_analyst_id,
                event_timestamp=dt.datetime.now(dt.timezone.utc),
                details="Approval request submitted"
            )

            db.add(audit_log)
            db.flush()
            db.commit()

            return success({
                "review_request_id": request.review_request_id,
                "status": request.status,
                "audit_event_id": audit_log.audit_id
            })

    except Exception as exc:
        logger.exception("Failed to create review request.")
        return error(
            "internal_error",
            f"Unable to request approval: {type(exc).__name__}: {exc}"
        )

# Outputs new status/audit event
# Transition validation
# Authorized role
@mcp.tool()
def update_complaint_status(complaint_id: str,target_status: str,reason: str):
    """
    Updates the status of a complaint.

    Use to close complaints after supervisor decisions, though updates must follow transition logic.

    Args:
        complaint_id (e.g. CMP001), target_status, reason

    Returns:
        Returns a ClosedComplaintOutput struct.
    """
    try:
        with get_tool_db() as db:
            complaint_service = get_complaint_service()

            complaint = complaint_service.get_by_id(
                db,
                complaint_id
            )

            if not complaint:
                return error("not_found", "Complaint not found.")

            previous_status = complaint.status

            complaint = complaint_service.change_status(
                db,
                complaint_id,
                target_status,
                reason
            )

            audit_log = AuditLog(
                entity_name="COMPLAINT",
                entity_id=complaint.complaint_id,
                action_type="UPDATE",
                performed_by=complaint.assigned_analyst_id,
                event_timestamp=dt.datetime.now(dt.timezone.utc),
                details=(
                    f"Updated complaint status from "
                    f"{previous_status} to {complaint.status}. "
                    f"Reason: {reason}"
                )
            )

            db.add(audit_log)
            db.flush()

            result = ComplaintStatusOutput(
                complaint_id = complaint.complaint_id,
                previous_status = previous_status,
                new_status = complaint.status,
                audit_event_id = audit_log.audit_id,
                updated_at = dt.datetime.now(dt.timezone.utc)
            )

            db.commit()

            return success(result)

    except Exception:
        logger.exception("Failed to update complaint status.")
        return error("internal_error", "Unable to update complaint status.")

# Outputs closed case/audit event
# Sensitive; BR-018/038
# Supervisor
@mcp.tool()
def close_complaint(complaint_id: str, resolution: str, communication_date: str):
    """
    Changes the status of a complaint to closed.

    Use to close complaints after supervisor decisions.

    Args:
        complaint_id (e.g. CMP001), resolution (reasoning/details regarding the closed complaint), communication_date

    Returns:
        Returns a ClosedComplaintOutput struct.
    """

    try:
        parsed_date = dt.date.fromisoformat(communication_date)

        with get_tool_db() as db:
            complaint_service = get_complaint_service()
            complaint = complaint_service.get_by_id(db, complaint_id)

            if not complaint:
                return error("not_found", "Complaint not found.")

            complaint = complaint_service.change_status(
                db,
                complaint_id=complaint_id,
                status="CLOSED"
            )

            audit_log = AuditLog(
                entity_name="COMPLAINT",
                entity_id=complaint.complaint_id,
                action_type="CLOSE",
                performed_by = complaint.assigned_analyst_id,
                event_timestamp = dt.datetime.now(dt.timezone.utc),
                details = resolution
            )

            db.add(audit_log)
            db.flush()

            result = CloseComplaintOutput(
                complaint_id = complaint.complaint_id,
                status = complaint.status.value,
                audit_event_id = audit_log.audit_id,
                resolution = resolution,
                closed_at = dt.datetime.now(dt.timezone.utc)
            )

            db.commit()
            return success(result)

    except ValueError:
        return error(
            "invalid_communication_date",
            "communication_date must use YYYY-MM-DD format."
        )

    except Exception:
        logger.exception("Failed to close complaint.")
        return error("internal_error", "Unable to close complaint.")

# Outputs decision/audit event
# Human Only
# Supervisor
@mcp.tool()
def record_approval_decision(review_request_id: str, decision: str, reason: str):
    """
    Writes a review_decision to the database.

    Use to record supervisor decisions on generated recommendations.

    Args:
        review_request_id, decision (e.g. ACCEPT, REJECT), reason

    Returns:
        Returns the created review_decision.
    """

    try:
        actor = get_authenticated_agent()

        if actor["role"] != "supervisor":
            return error(
                "unauthorized",
                "Only supervisors can record approval decisions."
            )

        if decision not in ["APPROVED", "REJECTED"]:
            return error(
                "invalid_decision",
                "Decision must be APPROVED or REJECTED."
            )

        if not reason or not reason.strip():
            return error("missing_reason", "A decision reason is required.")

        with get_tool_db() as db:
            review_request_service = get_review_request_service()

            review_request = review_request_service.get_by_id(db, review_request_id)

            if not review_request:
                return error(
                    "not_found",
                    "Review request not found."
                )

            if review_request.status not in [ApprovalStatus.PENDING, ApprovalStatus.UNDER_REVIEW]:
                return error("invalid_status", "Review request is not awaiting a decision.")

            if review_request.reviewer_id != actor["user_id"]:
                return error("unauthorized", "You are not the assigned reviewer for this request.")

            new_status = ApprovalStatus(decision)
            review_request.change_status(new_status)

            review_decision = ReviewDecision(
                decision_id=str(uuid.uuid4()),
                review_request_id=review_request_id,
                decision=decision,
                decision_reason=reason,
                decision_date=dt.datetime.now(
                    dt.timezone.utc
                )
            )

            db.add(review_decision)

            audit_log = AuditLog(
                entity_name="REVIEW_REQUEST",
                entity_id=review_request_id,
                action_type=decision,
                performed_by=actor["user_id"],
                event_timestamp=dt.datetime.now(
                    dt.timezone.utc
                ),
                details=reason
            )

            db.add(audit_log)
            db.flush()

            result = {
                "review_request_id": review_request_id,
                "decision_id": review_decision.decision_id,
                "decision": decision,
                "status": review_request.status.name,
                "audit_event_id": audit_log.audit_id
            }

            db.commit()

            return success(result)

    except PermissionError:
        logger.exception("Approval decision attempted without identity.")
        return error(
            "unauthorized",
            "Authenticated supervisor identity is required."
        )
    
    except Exception:
        logger.exception("Failed to record approval decision.")
        return error(
            "internal_error",
            "Unable to record approval decision."
        )

if __name__ == "__main__":
    mcp.run(transport="stdio")