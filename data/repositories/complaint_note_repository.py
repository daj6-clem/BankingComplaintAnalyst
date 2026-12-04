from sqlalchemy.orm import Session
from src.models.models import ComplaintNote


class ComplaintNoteRepository:
    def get_by_id(self, db:Session, note_id: str) -> ComplaintNote | None:
        self.db = db
        return (self.db.query(ComplaintNote)
                .filter(ComplaintNote.note_id == note_id)
                .first()
                )
    
    def get_for_complaint(self, db: Session, complaint_id: str) -> list[ComplaintNote]:
        self.db = db
        return (self.db.query(ComplaintNote).filter(
            ComplaintNote.complaint_id == complaint_id
        )
        .order_by(
            ComplaintNote.created_at.desc()
        )
        .all()
        )

        
    def create(self, db: Session, note: ComplaintNote):
        self.db = db
        self.db.add(note)
        self.db.commit()
        self.db.refresh(note)

        return note