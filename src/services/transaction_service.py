from sqlalchemy.orm import Session
from src.models.models import Transaction
from data.repositories.transaction_repository import TransactionRepository

class TransactionService:
    def __init__(self, repository:TransactionRepository):
        self.repo = repository

    def get_by_account_id(self, db, account_id):
        return self.repo.get_by_account_id(db, account_id)

    def get_deposits(self, db, account_id):
        return self.repo.get_deposits(db, account_id)