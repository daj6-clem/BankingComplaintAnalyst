from data.repositories.audit_log_repository import AuditLogRepository
from src.models.models import AuditLog
from sqlalchemy.orm import Session

class AuditLogService:

    def __init__(self, repository:AuditLogRepository):
        self.repo = repository

    def create(self, db, log:AuditLog):
        return self.repo.create(db, log)
