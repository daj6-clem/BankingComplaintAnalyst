from fastapi import APIRouter, HTTPException

from src.agent.investigation_agent2 import run_investigation


router = APIRouter()


@router.post("/investigations/{complaint_id}")
async def investigate_complaint(complaint_id: str):
    try:
        result = await run_investigation(complaint_id = complaint_id, investigation_id = "INV001")

        return result

    except Exception as e:
        raise HTTPException(status_code=500, detail = str(e))