from sqlalchemy.orm import Session
from src.models.models import ReviewDecision
from data.repositories.review_decision_repository import ReviewDecisionRepository

class ReviewDecisionService:
    def __init__(self, repository:ReviewDecisionRepository):
        self.repo = repository

    def get_by_id(self, db, decision_id):
        return self.repo.get_by_id(db, decision_id)
    
    def get_for_review_request(self, db, request_id):
        return self.repo.get_for_review_request(db, request_id)

    def create(self, db, decision:ReviewDecision):
        return self.repo.create(db, decision)