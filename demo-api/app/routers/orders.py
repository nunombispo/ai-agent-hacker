from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user
from app.db import get_db
from app.models import Account, Order
from app.schemas import OrderOut

router = APIRouter(prefix="/orders", tags=["orders"])


@router.get("", response_model=list[OrderOut])
def list_own_orders(
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    account = db.query(Account).filter(Account.user_id == current_user.id).first()
    if account is None:
        return []
    return db.query(Order).filter(Order.account_id == account.id).all()


# --- VULN: API1:2023 Broken Object Level Authorization ---------------------
# No check that the order's account belongs to `current_user`. Any
# authenticated user can walk `order_id` and pull ANY order, including the
# nested `AccountOut` (see schemas.py) with someone else's billing details
# and internal notes. This is the BOLA + excessive-data-exposure combo that
# turns "I can see order #4" into "I can see someone else's full billing
# profile."
@router.get("/{order_id}", response_model=OrderOut)
def read_order(
    order_id: int,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.query(Order).filter(Order.id == order_id).first()
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return order
