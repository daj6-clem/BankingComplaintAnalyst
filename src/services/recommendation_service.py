from sqlalchemy.orm import Session
from src.models.models import Recommendation
from data.repositories.recommendation_repository import RecommendationRepository

class RecommendationService:
    def __init__(self, repository:RecommendationRepository):
        self.repo = repository

    def create(self, db, recommendation:Recommendation):
        return self.repo.create(db, recommendation)