"""DemoShop API route registrations."""

from demo_shop.api.routes.auth import router as auth_router
from demo_shop.api.routes.cart import router as cart_router
from demo_shop.api.routes.products import router as products_router

__all__ = [
    "auth_router",
    "products_router",
    "cart_router",
]
