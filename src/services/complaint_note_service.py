from sqlalchemy.orm import Session
from src.models.models import ComplaintNote
from data.repositories.complaint_note_repository import ComplaintNoteRepository

class ComplaintNoteService:
    def __init__(self, repository:ComplaintNoteRepository):
        self.repo = repository

    def get_by_id(self, db, note_id:str):
        return self.repo.get_by_id(db, note_id)

    def get_for_complaint(self, db, complaint_id:str):
        return self.repo.get_for_complaint(db, complaint_id)

    def create(self, db, note:ComplaintNote):
        return self.repo.create(db, note)
