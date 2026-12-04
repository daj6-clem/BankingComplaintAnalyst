from __future__ import annotations

import datetime as dt
import uuid
import logging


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

# outputs customer record or not_found
# Read only; BR-004/027
# analyst/supervisor
@mcp.tool()
def get_customer(customer_id: str):

    """
    Retrieves a customer's information using their unique customer ID.

    Use to identify a cutomer or retrieve customer details associated with a complaint or investigation.
    
    Args:
        customer_id (e.g. CUS001)

    Returns:
        Customer information and details. Returns not_found if customer does not exist.
    """
    try:
        with get_tool_db() as db:
            customer_service = get_customer_service()
            customer = customer_service.get_by_id(db, customer_id)

            if not customer:
                return error("not_found", "Customer not found.")

            result = CustomerOutput.model_validate(customer)
            return success(result.model_dump(mode="json"))

    except Exception:
        logger.exception("Failed to retreive customer.")
        return error("internal_error", "Unable to retrieve customer.")

# outputs account summaries
# Read only, minimize fields
# analyst/supervisor
@mcp.tool()
def get_accounts(customer_id: str):
    """
    Retrieves the account information associated with a customer_id.

    Use to identify the account or account(s) for a given customer's complaint.

    Args:
        customer_id (e.g. CUS001)

    Returns:

    """
    try:
        with get_tool_db() as db:
            account_service = get_account_service()
            accounts = account_service.get_for_customer(db, customer_id)

            results = [
                AccountOutput.model_validate(account)
                for account in accounts
            ]
            
            return success(results)

    except Exception:
        logger.exception("Failed to retrieve accounts.")
        return error("internal_error", "Unable to retreive accounts.")

# outputs complaint details/history
# Read only
# analyst/supervisor
@mcp.tool()
def get_complaint(complaint_id: str):
    try:
        with get_tool_db() as db:
            complaint_service = get_complaint_service()
            complaint = complaint_service.get_by_id(db, complaint_id)

            if not complaint:
                return error("not_found", "Complaint not found.")

            csh = complaint_service.get_csh_history_for_complaint(db, complaint_id)
            result = {
                "complaint": ComplaintOutput.model_validate(complaint).model_dump(mode="json"),

                "status_history": [ComplaintStatusHistoryOutput.model_validate(item)
                                   .model_dump(mode="json")
                                   for item in csh
                ]
            }
            return success(result)
    except Exception:
        logger.exception("Failed to retrieve complaint.")
        return error(
            "internal_error",
            "Unable to retreive complaint."
        )

# outputs ranked evidence with metadata
# Current version/access filters
# analyst/supervisor
@mcp.tool()
def search_policy(query: str, filters: PolicyFilters, top_k: int = 5):
    # RAG database, go through RAG pipeline
    # Retrieve approved Policy Chunks

    try:
        retrieval_service = get_retrieval_service()
        chunks = retrieval_service.retrieve(
            query = query, 
            top_k = top_k, 
            document_type = filters.document_type, 
            version = filters.version,
            access_label = filters.access_label,
            rerank = True
        )

        results = []

        for chunk in chunks:
            metadata = chunk["metadata"]

            evidence = PolicyEvidenceOutput(chunk_id = chunk["chunk_id"],
                                            document_id = metadata["document_id"],
                                            title = metadata["title"],
                                            section = metadata["section"],
                                            content = chunk["text"],
                                            version = metadata["version"],
                                            score = chunk["score"])

            results.append(evidence)

        return success(results)

    except Exception:
        logger.exception("Policy retrieval failed")
        return error(
            "RETRIEVAL_ERROR",
            "Unable to retrieve policy evidence"
        )

# Outputs new status/audit event
# Transition validation
# Authorized role
@mcp.tool()
def update_complaint_status(
    complaint_id: str,
    target_status: str,
    reason: str
):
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
def close_complaint(complaint_id: str, resolution: str, communication_date: str, evidence_refs: list[str]):
    try:
        parsed_date = dt.date.fromisoformat(communication_date)

        with get_tool_db() as db:
            complaint_service = get_complaint_service()
            complaint = complaint_service.get_by_id(db, complaint_id)

            if not complaint:
                return error("not_found", "Complaint not found.")

            if not evidence_refs:
                return error("missing_evidence", "Evidence references are required.")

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

#@mcp.tool()
def get_transactions(account_id: str):
    try:
        with get_tool_db() as db:
            transaction_service = get_transaction_service()
            transactions = transaction_service.get_by_account_id(db, account_id)
            
            results = [
                TransactionOutput.model_validate(transaction)
                for transaction in transactions
            ]
            return success(results)

    except Exception:
        logger.exception("Failed to retrieve transactions.")
        return error("internal_error", "Unable to retrieve transactions.")

#@mcp.tool()
def get_deposits(account_id: str):
    try:
        with get_tool_db() as db:
            transaction_service = get_transaction_service()
            deposits = transaction_service.get_deposits(db, account_id)
            
            results = [
                TransactionOutput.model_validate(deposit)
                for deposit in deposits
            ]
            return success(results)

    except Exception:
        logger.exception("Failed to retrieve deposits.")
        return error(
            "internal_error",
            "Unable to retrieve deposits."
        )

#@mcp.tool()
def get_fee_history(account_id: str):
    try:
        with get_tool_db() as db:
            fee_service = get_fee_service()
            fees = fee_service.get_by_account_id(db, account_id)

            results = [
                FeeOutput.model_validate(fee)
                for fee in fees
            ]
            return success(results)

    except Exception:
        logger.exception("Failed to retrieve fee history.")
        return error(
            "internal_error",
            "Unable to retreive fee history."
        )

@mcp.tool()
def create_recommendation(investigation_id: str, recommendation_text: str, confidence_score: float):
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


#@mcp.tool()
def get_complaint_evidence(complaint_id: str):

    complaint = get_complaint(complaint_id)

    if not complaint["success"]:
        return complaint

    complaint_data = complaint["data"]["complaint"]

    customer_id = complaint_data["customer_id"]
    account_id = complaint_data["account_id"]

    if not account_id:
        return error(
            "MISSING_ACCOUNT",
            "Complaint does not have an associated account"
        )

    customer = get_customer(customer_id)
    accounts = get_accounts(customer_id)
    transactions = get_transactions(account_id)
    deposits = get_deposits(account_id)
    fees = get_fee_history(account_id)

    return success({
        "complaint": complaint_data,
        "customer": customer,
        "accounts": accounts,
        "transactions": transactions,
        "deposits": deposits,
        "fees": fees
    })

# outputs note ID/audit event
# Parameterized, no secrets
# Analyst, Supervisor
@mcp.tool()
def create_case_note(
    complaint_id: str,
    note: str,
    evidence_refs: list[str]
):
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
def request_approval(
    complaint_id: str,
    recommendation_id: str,
    reviewer_id: str
):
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

# Outputs decision/audit event
# Human Only
# Supervisor
@mcp.tool()
def record_approval_decision(
    review_request_id: str,
    decision: str,
    reason: str
):
    try:

        if decision not in ["APPROVED", "REJECTED"]:
            return error(
                "invalid_decision",
                "Decision must be APPROVED or REJECTED."
            )

        with get_tool_db() as db:

            review_request = (
                db.query(ReviewRequest)
                .filter(
                    ReviewRequest.review_request_id
                    == review_request_id
                )
                .first()
            )

            if not review_request:
                return error(
                    "not_found",
                    "Review request not found."
                )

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

            review_request.status = decision

            audit_log = AuditLog(
                entity_name="REVIEW_REQUEST",
                entity_id=review_request_id,
                action_type=decision,
                performed_by=review_request.reviewer_id,
                event_timestamp=dt.datetime.now(
                    dt.timezone.utc
                ),
                details=reason
            )

            db.add(audit_log)
            db.flush()

            db.commit()

            return success({
                "decision_id": review_decision.decision_id,
                "review_request_id": review_request_id,
                "status": review_request.status,
                "audit_event_id": audit_log.audit_id
            })

    except Exception:
        logger.exception(
            "Failed to record approval decision."
        )

        return error(
            "internal_error",
            "Unable to record approval decision."
        )

@mcp.tool()
def submit_approval_decision(review_request_id: str, reviewer_id: str, decision: str, decision_reason:str):
    try:
        with get_tool_db() as db:
            review_request_service = get_review_request_service()

            review_request = review_request_service.get_by_id(db, review_request_id)

            if not review_request:
                return error("not_found", "Review Request not found.")

            if review_request.status not in [ApprovalStatus.PENDING, ApprovalStatus.UNDER_REVIEW]:
                return error("invalid_decision", "Decision must be APPROVED, REJECTED, ESCALATED, OR REQUEST_CHANGES.")

            if decision not in ["APPROVED", "REJECTED", "ESCALATED", "REQUEST_CHANGES"]:
                return error("invalid_decision", "Decision must be APPROVED, REJECTED, ESCALATED, or REQUEST_CHANGES.")

            new_status = ApprovalStatus(decision)
            review_request.change_status(new_status)

            review_decision = ReviewDecision(
                decision_id=str(uuid.uuid4()),
                review_request_id=review_request_id,
                decision=decision,
                decision_reason=decision_reason,
                decision_date=dt.datetime.now(dt.timezone.utc)
            )

            db.add(review_decision)

            audit_log = AuditLog(
                entity_name="REVIEW_REQUEST",
                entity_id=review_request_id,
                action_type=decision,
                performed_by=reviewer_id,
                event_timestamp=dt.datetime.now(dt.timezone.utc),
                details=decision_reason
            )

            db.add(audit_log)

            db.commit()

            return success({
                "review_request_id": review_request_id,
                "decision_id": review_decision.decision_id,
                "decision": decision,
                "status": review_request.status.name,
                "audit_event_id": audit_log.audit_id
            })
            
    except Exception:
        logger.exception("Failed to record approval decision.")
        return error("internal_error", "Unable to record approval decision.")



if __name__ == "__main__":
    mcp.run(transport="stdio")