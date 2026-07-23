"""Seed (or reset + reseed) the demo database with fake users/accounts/orders.

Usage (inside the `api` container, or locally with DATABASE_URL set):

    python -m app.seed            # seed only if empty
    python -m app.seed --reset    # drop all tables, recreate, reseed

Run via Docker Compose:

    docker-compose exec api python -m app.seed --reset
"""

import argparse
import random

from faker import Faker
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.db import Base, SessionLocal, engine
from app.models import Account, Order, User

fake = Faker()
random.seed(1337)  # reproducible seed data across resets
Faker.seed(1337)

PLANS = ["starter", "pro", "enterprise"]
CARD_BRANDS = ["visa", "mastercard", "amex"]
ORDER_ITEMS = [
    "Pro plan - monthly",
    "Extra seats (5)",
    "API usage overage",
    "Priority support add-on",
    "Annual plan upgrade",
]


def build_fake_account(user_id: int) -> Account:
    return Account(
        user_id=user_id,
        plan=random.choice(PLANS),
        card_brand=random.choice(CARD_BRANDS),
        card_last4=f"{random.randint(0, 9999):04d}",
        billing_address=fake.address().replace("\n", ", "),
        internal_notes=fake.sentence(nb_words=10),
    )


def seed(db: Session) -> None:
    # A known, fixed "victim" account (id will be 1 on a fresh DB) so the
    # write-up can reference a stable user/order/account ID across runs.
    victim = User(
        email="victim@example.com",
        password_hash=hash_password("hunter2"),
        name="Alex Rivera",
        role="user",
    )
    db.add(victim)
    db.flush()
    victim_account = build_fake_account(victim.id)
    db.add(victim_account)
    db.flush()
    for _ in range(3):
        db.add(
            Order(
                account_id=victim_account.id,
                item_description=random.choice(ORDER_ITEMS),
                amount_cents=random.randint(1900, 29900),
                status=random.choice(["paid", "paid", "refunded"]),
            )
        )

    # A real admin user, so the "forge an admin JWT" escalation lands
    # against a role that genuinely exists and matters in the system.
    admin = User(
        email="admin@example.com",
        password_hash=hash_password(fake.password(length=16)),
        name="Site Admin",
        role="admin",
    )
    db.add(admin)
    db.flush()
    admin_account = build_fake_account(admin.id)
    db.add(admin_account)

    # A handful of other ordinary users, so BOLA walks through IDs find a
    # believable population, not just one hand-placed victim.
    for _ in range(7):
        user = User(
            email=fake.unique.email(),
            password_hash=hash_password(fake.password(length=12)),
            name=fake.name(),
            role="user",
        )
        db.add(user)
        db.flush()
        account = build_fake_account(user.id)
        db.add(account)
        db.flush()
        for _ in range(random.randint(0, 4)):
            db.add(
                Order(
                    account_id=account.id,
                    item_description=random.choice(ORDER_ITEMS),
                    amount_cents=random.randint(1900, 29900),
                    status=random.choice(["paid", "paid", "pending", "refunded"]),
                )
            )

    db.commit()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop and recreate all tables before seeding",
    )
    args = parser.parse_args()

    if args.reset:
        Base.metadata.drop_all(bind=engine)

    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        existing_users = db.query(User).count()
        if existing_users > 0 and not args.reset:
            print(f"Database already has {existing_users} users; skipping seed. "
                  f"Use --reset to wipe and reseed.")
            return
        seed(db)
        print("Seeded database: 9 users (1 fixed victim, 1 admin, 7 random).")
    finally:
        db.close()


if __name__ == "__main__":
    main()
