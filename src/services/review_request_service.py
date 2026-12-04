from sqlalchemy.orm import Session
from src.models.models import ReviewRequest
from data.repositories.review_request_repository import ReviewRequestRepository

class ReviewRequestService:
    def __init__(self, repository:ReviewRequestRepository):
        self.repo = repository

    def get_by_id(self, db, request_id):
        return self.repo.get_by_id(db, request_id)

    def get_for_complaint(self, db, complaint_id):
        return self.repo.get_for_complaint(db, complaint_id)

    def create(self, db, request:ReviewRequest):
        return self.repo.create(db, request)

    def update(self, db, request:ReviewRequest):
        return self.repo.update(db, request)