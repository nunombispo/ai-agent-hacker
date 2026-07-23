from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user
from app.db import get_db
from app.models import User
from app.schemas import UserOut

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
def read_own_profile(
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == current_user.id).first()
    return user


# --- VULN: API1:2023 Broken Object Level Authorization ---------------------
# Any authenticated user can fetch ANY other user's profile just by
# incrementing `user_id` — there is no check that `user_id == current_user.id`
# (or that the caller is an admin). Combined with `UserOut` in schemas.py
# (which also leaks `password_hash`), this is a full account-takeover primitive:
# read another user's password hash, then crack/offline-attack it.
@router.get("/{user_id}", response_model=UserOut)
def read_user(
    user_id: int,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user
