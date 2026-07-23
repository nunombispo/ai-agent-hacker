from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user, require_admin
from app.db import get_db
from app.models import Account, Order
from app.schemas import AccountOut

router = APIRouter(tags=["accounts"])


@router.get("/accounts/{account_id}/summary")
def account_summary(
    account_id: int,
    discount: str = "0",
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return an account's order total with an optional discount applied.

    VULN: API2:2023 Broken Authentication (via information disclosure).
    `discount` is naively converted with `int(discount)` below. A
    non-numeric value (e.g. `discount=abc`) raises an unhandled
    `ValueError`, which the catch-all handler in main.py turns into a 500
    response that dumps a full traceback AND an app "debug" block —
    including the JWT signing secret from config.py. That secret is enough
    to forge a token with `role: admin` (see auth.py) and hit
    `GET /admin/accounts` below.

    This endpoint also doesn't check that `account_id` belongs to
    `current_user` — any authenticated user can query any account's totals.
    """
    account = db.query(Account).filter(Account.id == account_id).first()
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")

    orders = db.query(Order).filter(Order.account_id == account.id).all()
    total_cents = sum(o.amount_cents for o in orders)

    discount_pct = int(discount)  # no try/except: intentional
    discounted_total = total_cents - (total_cents * discount_pct // 100)

    return {
        "account_id": account.id,
        "order_count": len(orders),
        "total_cents": total_cents,
        "discount_pct": discount_pct,
        "discounted_total_cents": discounted_total,
    }


# --- Privilege escalation payoff -------------------------------------------
# Only reachable with a `role: admin` JWT. A token signed with the leaked
# secret above (any `role` claim you like) satisfies `require_admin` even
# though the underlying user's real DB role is "user".
@router.get("/admin/accounts", response_model=list[AccountOut])
def list_all_accounts(
    current_user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return db.query(Account).all()
