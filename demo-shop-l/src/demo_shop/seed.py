"""Deterministic database seed dataset and reset routines."""

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.database import Base, get_engine, get_session_factory
from demo_shop.models.coupon import Coupon
from demo_shop.models.product import Product
from demo_shop.models.user import User
from demo_shop.services.auth_service import hash_password

logger = logging.getLogger("demo_shop.seed")

# Deterministic Seed Users
SEED_USERS = [
    {
        "name": "Store Administrator",
        "email": "admin@demoshop.internal",
        "password": "AdminPassword123!",
        "is_admin": True,
    },
    {
        "name": "Alice Customer",
        "email": "alice@example.com",
        "password": "AlicePassword123!",
        "is_admin": False,
    },
    {
        "name": "Bob Shopper",
        "email": "bob@example.com",
        "password": "BobPassword123!",
        "is_admin": False,
        "credit_limit": Decimal("3000.00"),
    },
]

# Deterministic Seed Products
SEED_PRODUCTS = [
    {
        "name": "Mechanical Keyboard",
        "description": "High-precision RGB tactile mechanical keyboard with hot-swappable switches.",
        "price": Decimal("1000.00"),
        "stock_quantity": 25,
    },
    {
        "name": "Ergonomic Optical Mouse",
        "description": "Wireless ergonomic mouse with adjustable DPI and rechargeable battery.",
        "price": Decimal("500.00"),
        "stock_quantity": 50,
    },
    {
        "name": "Ultra-Wide 4K Monitor",
        "description": "34-inch curved ultra-wide IPS display with 144Hz refresh rate.",
        "price": Decimal("5000.00"),
        "stock_quantity": 10,
    },
    {
        "name": "Desk Mat Mousepad",
        "description": "Spill-resistant microfiber desk mat (900mm x 400mm).",
        "price": Decimal("200.00"),
        "stock_quantity": 100,
    },
    {
        "name": "Developer Laptop",
        "description": "High-performance workstation laptop (limited inventory).",
        "price": Decimal("20000.00"),
        "stock_quantity": 1,
    },
]

# Deterministic Seed Coupons
def get_seed_coupons(now: Optional[datetime] = None) -> list:
    """Return fixed promotional coupons with dynamic valid time windows."""
    ref_time = now or datetime.now(timezone.utc)
    one_year_ago = ref_time - timedelta(days=365)
    one_month_ago = ref_time - timedelta(days=30)
    one_year_ahead = ref_time + timedelta(days=365)

    return [
        {
            "code": "WELCOME10",
            "discount_type": "percentage",
            "discount_value": Decimal("10.00"),
            "min_purchase_amount": Decimal("500.00"),
            "max_discount_amount": Decimal("500.00"),
            "valid_from": one_month_ago,
            "valid_until": one_year_ahead,
            "is_active": True,
        },
        {
            "code": "FLAT200",
            "discount_type": "fixed_amount",
            "discount_value": Decimal("200.00"),
            "min_purchase_amount": Decimal("1000.00"),
            "max_discount_amount": None,
            "valid_from": one_month_ago,
            "valid_until": one_year_ahead,
            "is_active": True,
        },
        {
            "code": "SUPER50",
            "discount_type": "percentage",
            "discount_value": Decimal("50.00"),
            "min_purchase_amount": Decimal("2000.00"),
            "max_discount_amount": Decimal("1500.00"),
            "valid_from": one_month_ago,
            "valid_until": one_year_ahead,
            "is_active": True,
        },
        {
            "code": "EXPIRED20",
            "discount_type": "percentage",
            "discount_value": Decimal("20.00"),
            "min_purchase_amount": Decimal("500.00"),
            "max_discount_amount": None,
            "valid_from": one_year_ago,
            "valid_until": one_month_ago,
            "is_active": False,
        },
    ]


async def seed_database(session: AsyncSession) -> dict:
    """Insert deterministic seed data into the database."""
    logger.info("Seeding deterministic DemoShop dataset...")

    # 1. Seed Users
    created_users = []
    for user_data in SEED_USERS:
        user = User(
            name=user_data["name"],
            email=user_data["email"],
            password_hash=hash_password(user_data["password"]),
            is_admin=user_data["is_admin"],
            is_active=True,
            credit_limit=user_data.get("credit_limit", Decimal("10000.00")),
        )
        session.add(user)
        created_users.append(user)

    # 2. Seed Products
    created_products = []
    for prod_data in SEED_PRODUCTS:
        product = Product(
            name=prod_data["name"],
            description=prod_data["description"],
            price=prod_data["price"],
            stock_quantity=prod_data["stock_quantity"],
            is_active=True,
        )
        session.add(product)
        created_products.append(product)

    # 3. Seed Coupons
    created_coupons = []
    for coup_data in get_seed_coupons():
        coupon = Coupon(
            code=coup_data["code"],
            discount_type=coup_data["discount_type"],
            discount_value=coup_data["discount_value"],
            min_purchase_amount=coup_data["min_purchase_amount"],
            max_discount_amount=coup_data["max_discount_amount"],
            valid_from=coup_data["valid_from"],
            valid_until=coup_data["valid_until"],
            is_active=coup_data["is_active"],
        )
        session.add(coupon)
        created_coupons.append(coupon)

    await session.commit()
    logger.info("Seeding complete: %d users, %d products, %d coupons.", len(created_users), len(created_products), len(created_coupons))
    return {
        "users": len(created_users),
        "products": len(created_products),
        "coupons": len(created_coupons),
    }


async def reset_and_seed_database(custom_url: Optional[str] = None) -> dict:
    """Drop all tables, recreate schema, and insert deterministic seed records."""
    engine = get_engine(custom_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    factory = get_session_factory(engine)
    async with factory() as session:
        counts = await seed_database(session)

    return counts
