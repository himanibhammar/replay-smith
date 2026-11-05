"""DemoShop data access repositories."""

from demo_shop.repositories.cart_repo import CartRepository
from demo_shop.repositories.coupon_repo import CouponRepository
from demo_shop.repositories.order_repo import OrderRepository
from demo_shop.repositories.product_repo import ProductRepository
from demo_shop.repositories.user_repo import UserRepository

__all__ = [
    "UserRepository",
    "ProductRepository",
    "CartRepository",
    "CouponRepository",
    "OrderRepository",
]
