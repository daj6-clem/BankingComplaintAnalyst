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
mcp = FastMCP("SearchTools")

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
        Account information and details. Returns not_found if account does not exist.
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
    """
    Retrieves the complaint information associated with a complaint_id.

    Use to identify relevant information for a given customer's complaint.

    Args:
        complaint_id (e.g. CMP001)

    Returns:
        Complaint information and details. Returns not_found if complaint does not exist.
    """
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

@mcp.tool()
def get_transactions(account_id: str):
    """
    Retrieves the transaction information associated with a given account.

    Use to identify relevant information for a given customer's transaction history.

    Args:
        account_id (e.g. ACC001)

    Returns:
        Transaction history and details. Returns not_found if transaction history does not exist.
    """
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

@mcp.tool()
def get_deposits(account_id: str):
    """
    Retrieves the transaction information associated with a given account where the transaction type is Deposit.

    Use to identify relevant information for a given customer's deposit history.

    Args:
        account_id (e.g. ACC001)

    Returns:
        Deposit history and details. Returns not_found if history does not exist.
    """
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

@mcp.tool()
def get_fee_history(account_id: str):
    """
    Retrieves the fee information associated with a given account.

    Use to identify relevant information for a given customer's fee history.

    Args:
        account_id (e.g. ACC001)

    Returns:
        Fee history and details. Returns not_found if fee history does not exist.
    """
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

# outputs ranked evidence with metadata
# Current version/access filters
# analyst/supervisor
@mcp.tool()
def search_policy(query: str, filters: PolicyFilters, top_k: int = 5):
    """
    Retrieves the relevant policy chunks for a given query.

    Use to identify relevant policy for a given complaint's handling.

    Args:
        query, filters (document type, version, access label), top_k

    Returns:
        An array of chunks and metadata that match the query. Returns RETRIEVAL_ERROR if failed to retrieve.
    """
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

            evidence = PolicyEvidenceOutput(
                chunk_id = chunk["chunk_id"],
                document_id = metadata["document_id"],
                title = metadata["title"],
                section = metadata["section"],
                content = chunk["text"],
                version = metadata["version"],
                score = chunk["score"]
            )

            results.append(evidence)

        return success(results)

    except Exception:
        logger.exception("Policy retrieval failed")
        return error(
            "RETRIEVAL_ERROR",
            "Unable to retrieve policy evidence"
        )


if __name__ == "__main__":
    mcp.run(transport="stdio")