from sqlalchemy.orm import Session
from src.models.models import ReviewDecision

class ReviewDecisionRepository:

    def get_by_id(self, db:Session, decision_id: str) -> ReviewDecision | None:
        self.db = db
        return (self.db.query(ReviewDecision).filter(
            ReviewDecision.decision_id == decision_id
        )
        .first()
        )

    def get_for_review_request(self, db:Session, review_request_id: str) -> list[ReviewDecision]:
        self.db = db
        return (
            self.db.query(ReviewDecision)
            .filter(
                ReviewDecision.review_request_id
                == review_request_id
            )
            .order_by(
                ReviewDecision.decision_date.desc()
            )
            .all()
        )

    def create(self, db:Session, review_decision: ReviewDecision) -> ReviewDecision:
        self.db = db
        self.db.add(review_decision)
        self.db.commit()
        self.db.refresh(review_decision)
        return review_decision