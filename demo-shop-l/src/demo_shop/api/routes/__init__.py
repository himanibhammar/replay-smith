"""DemoShop API route registrations."""

from demo_shop.api.routes.admin_reset import router as admin_reset_router
from demo_shop.api.routes.auth import router as auth_router
from demo_shop.api.routes.cart import router as cart_router
from demo_shop.api.routes.checkout import router as checkout_router
from demo_shop.api.routes.coupons import router as coupons_router
from demo_shop.api.routes.orders import router as orders_router
from demo_shop.api.routes.products import router as products_router
from demo_shop.api.routes.storefront import router as storefront_router

__all__ = [
    "auth_router",
    "products_router",
    "cart_router",
    "coupons_router",
    "checkout_router",
    "orders_router",
    "admin_reset_router",
    "storefront_router",
]
