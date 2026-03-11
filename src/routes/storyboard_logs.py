"""Storyboard logs routes. Same paths as backend /api/storyboard-logs."""
from fastapi import APIRouter, HTTPException

from src.services import storyboard_log_store

router = APIRouter()


@router.get("/")
def list_logs():
    try:
        logs = storyboard_log_store.get_logs()
        return {"logs": logs}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{id}")
def get_log(id: str):
    try:
        log = storyboard_log_store.get_log_by_id(id)
        if not log:
            raise HTTPException(status_code=404, detail="Log not found")
        return {"log": log}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{id}")
def delete_log(id: str):
    try:
        storyboard_log_store.delete_log(id)
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/")
def clear_logs():
    try:
        storyboard_log_store.clear_logs()
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
