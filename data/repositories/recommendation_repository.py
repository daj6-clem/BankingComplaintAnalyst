from sqlalchemy.orm import Session
from src.models.models import Recommendation


class RecommendationRepository:

    def create(self, db:Session, recommendation: Recommendation):
        self.db = db
        self.db.add(recommendation)
        self.db.commit()
        self.db.refresh(recommendation)
        return recommendation