from sqlalchemy.orm import Session
from src.models.models import Fee
from data.repositories.fee_repository import FeeRepository

class FeeService:
    def __init__(self, repository:FeeRepository):
        self.repo = repository

    def get_by_account_id(self, db, account_id:str):
        return self.repo.get_by_account_id(db, account_id)
        

    def get_by_active_fees(self, db, account_id: str):
        return self.repo.get_by_active_fees(db, account_id)