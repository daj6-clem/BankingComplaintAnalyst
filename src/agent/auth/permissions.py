from enum import Enum


class Permission(str, Enum):
    READ_CUSTOMER = "read_customer"
    READ_COMPLAINT = "read_complaint"
    READ_ACCOUNTS = "read_accounts"
    READ_TRANSACTIONS = "read_transactions"
    READ_DEPOSITS = "read_deposits"
    READ_FEE_HISTORY = "read_fee_history"
    READ_POLICY = "read_policy"

    CREATE_RECOMMENDATION = "create_recommendation"
    CREATE_CASE_NOTE = "create_case_note"

    UPDATE_COMPLAINT = "update_complaint"
    CLOSE_COMPLAINT = "close_complaint"

    REQUEST_APPROVAL = "request_approval"
    RECORD_APPROVAL = "record_approval"

ROLE_PERMISSIONS = {
    "analyst": {
        Permission.READ_CUSTOMER,
        Permission.READ_COMPLAINT,
        Permission.READ_ACCOUNTS,
        Permission.READ_TRANSACTIONS,
        Permission.READ_DEPOSITS,
        Permission.READ_FEE_HISTORY,
        Permission.READ_POLICY,
        Permission.CREATE_RECOMMENDATION,
        Permission.CREATE_CASE_NOTE,
        Permission.UPDATE_COMPLAINT,
        Permission.REQUEST_APPROVAL,
    },
    "supervisor": {
        Permission.READ_CUSTOMER,
        Permission.READ_COMPLAINT,
        Permission.READ_ACCOUNTS,
        Permission.READ_TRANSACTIONS,
        Permission.READ_DEPOSITS,
        Permission.READ_FEE_HISTORY,
        Permission.READ_POLICY,
        Permission.CREATE_RECOMMENDATION,
        Permission.CREATE_CASE_NOTE,
        Permission.CLOSE_COMPLAINT,
        Permission.RECORD_APPROVAL,
    },
}

TOOL_PERMISSIONS = {
    "get_customer": Permission.READ_CUSTOMER,
    "get_complaint": Permission.READ_COMPLAINT,
    "get_accounts": Permission.READ_ACCOUNTS,
    "get_transactions": Permission.READ_TRANSACTIONS,
    "get_deposits": Permission.READ_DEPOSITS,
    "get_fee_history": Permission.READ_FEE_HISTORY,
    "search_policy": Permission.READ_POLICY,

    "create_recommendation": Permission.CREATE_RECOMMENDATION,
    "create_case_note": Permission.CREATE_CASE_NOTE,

    "update_complaint_status": Permission.UPDATE_COMPLAINT,
    "close_complaint": Permission.CLOSE_COMPLAINT,

    "request_approval": Permission.REQUEST_APPROVAL,
    "record_approval_decision": Permission.RECORD_APPROVAL,
}


def get_permissions(role: str) -> set[Permission]:
    return ROLE_PERMISSIONS.get(role, set())