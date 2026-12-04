from sqlalchemy.orm import Session
from src.models.models import ReviewRequest

class ReviewRequestRepository:
    def get_by_id(self, db:Session, review_request_id: str) -> ReviewRequest | None:
        self.db = db
        return (
            self.db.query(ReviewRequest)
            .filter(ReviewRequest.review_request_id == review_request_id)
            .first()
        )

    def get_for_complaint(self, db:Session, complaint_id: str) -> list[ReviewRequest]:
        self.db = db
        return (self.db.query(ReviewRequest)
                .filter(ReviewRequest.complaint_id == complaint_id)
                .all()
                )

    def create(self, db:Session, review_request: ReviewRequest) -> ReviewRequest:
        self.db = db
        self.db.add(review_request)
        self.db.commit()
        self.db.refresh(review_request)
        return review_request

    def update(self, db:Session, review_request: ReviewRequest) -> ReviewRequest:
        self.db = db
        self.db.commit()
        self.db.refresh(review_request)
        return review_request