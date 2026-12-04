from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict
from typing import Any


# ORM serialization configuration
class ORMOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# DATABASE RECORD OUTPUTS

class CustomerOutput(ORMOutput):
    customer_id: str
    first_name: str
    last_name: str
    email: str | None = None
    phone_number: str | None = None
    segment: str | None = None
    date_created: datetime | None = None


class AccountOutput(ORMOutput):
    account_id: str
    customer_id: str
    account_number: str
    account_type: str
    status: str
    current_balance: float | None = None
    opened_date: datetime


class ComplaintOutput(ORMOutput):
    complaint_id: str
    customer_id: str
    account_id: str | None = None
    channel: str
    category: str
    complaint_text: str
    priority: str | None = None
    status: str
    received_at: datetime
    assigned_analyst_id: str | None = None


class ComplaintStatusHistoryOutput(ORMOutput):
    history_id: int
    complaint_id: str
    old_status: str | None = None
    new_status: str
    changed_by: str | None = None
    changed_at: datetime | None = None
    comments: str | None = None


class TransactionOutput(ORMOutput):
    transaction_id: str
    account_id: str
    transaction_type: str
    amount: Decimal
    processed_at: datetime
    balance_before: Decimal | None = None
    balance_after: Decimal | None = None
    description: str | None = None


class FeeOutput(ORMOutput):
    fee_id: str
    account_id: str
    transaction_id: str | None = None
    fee_type: str
    amount: Decimal
    charged_at: datetime
    reversed_flag: int | None = None


class ComplaintNoteOutput(ORMOutput):
    note_id: str
    complaint_id: str
    note_text: str
    evidence_refs: list[str] | None = None
    created_at: datetime | None = None


# POLICY OUTPUT

class PolicyEvidenceOutput(BaseModel):
    chunk_id: str
    document_id: str
    title: str
    section: str
    content: str
    version: str
    score: float


# TOOL RESPONSE OUTPUTS

class ToolError(BaseModel):
    code: str
    message: str


class ToolResponse(BaseModel):
    success: bool
    data: Any = None
    error: ToolError | None = None


# ACTION OUTPUTS

class ComplaintStatusOutput(BaseModel):
    complaint_id: str
    previous_status: str
    new_status: str
    audit_event_id: str
    updated_at: datetime


class CloseComplaintOutput(BaseModel):
    complaint_id: str
    status: str
    audit_event_id: str
    resolution: str
    closed_at: datetime


class RecommendationOutput(BaseModel):
    recommendation_id: str


class CaseNoteOutput(BaseModel):
    note_id: str
    complaint_id: str


class ApprovalRequestOutput(BaseModel):
    review_request_id: str
    complaint_id: str
    status: str


class ApprovalDecisionOutput(BaseModel):
    decision_id: str
    review_request_id: str
    decision: str


# POLICY FILTERS
class PolicyFilters(BaseModel):
    document_type: str | None = None
    version : str | None = None
    access_label : str | None = None