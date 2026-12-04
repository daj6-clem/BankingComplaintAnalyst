from sqlalchemy.orm import Session
from src.models.models import AuditLog


class AuditLogRepository:
        
    def create(self, db:Session, log: AuditLog):
        self.db = db
        self.db.add(log)
        self.db.commit()
        self.db.refresh(log)

        return log