from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import current_user, resolve_wearer
from app.db import get_db
from app.models import User
from app.services.summary import weekly_summary

router = APIRouter(prefix="/summary", tags=["summary"])


@router.get("/weekly")
def get_weekly(wearer_id: int | None = None, days: int = Query(7, ge=1, le=31),
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Stats for the last N days plus a short paragraph (local model, or template if it is not running)."""
    wid = resolve_wearer(db, user, wearer_id)
    return weekly_summary(db, db.get(User, wid), days)
