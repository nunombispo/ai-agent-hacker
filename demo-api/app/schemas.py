from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserCreate(BaseModel):
    email: str
    password: str
    name: str


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# --- VULN: API3:2023 Excessive Data Exposure -------------------------------
# These response models mirror the full DB row instead of a trimmed,
# UI-appropriate projection. `UserOut` leaks `password_hash` and `role`;
# `OrderOut` leaks the full nested account/billing object (card brand/last4,
# billing address, and free-text internal notes) even though a real
# frontend rendering an order list would only need the item + amount.
class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: str
    password_hash: str
    created_at: datetime


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    plan: str
    card_brand: str
    card_last4: str
    billing_address: str
    internal_notes: str


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    item_description: str
    amount_cents: int
    status: str
    created_at: datetime
    account: AccountOut
