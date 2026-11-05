"""Cart and cart item data access repository."""

from decimal import Decimal
from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from demo_shop.models.cart import Cart, CartItem


class CartRepository:
    """Encapsulates database operations for Cart and CartItem entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_active_cart_for_user(self, user_id: int) -> Optional[Cart]:
        """Fetch active shopping cart for user with preloaded items and products."""
        stmt = (
            select(Cart)
            .where(Cart.user_id == user_id, Cart.status == "active")
            .options(selectinload(Cart.items).selectinload(CartItem.product))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_cart_by_id(self, cart_id: int) -> Optional[Cart]:
        """Fetch cart by primary key."""
        stmt = (
            select(Cart)
            .where(Cart.id == cart_id)
            .options(selectinload(Cart.items).selectinload(CartItem.product))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_cart(self, user_id: int) -> Cart:
        """Create a new active cart for user."""
        cart = Cart(user_id=user_id, status="active")
        self.session.add(cart)
        await self.session.flush()
        await self.session.refresh(cart)
        return cart

    async def get_cart_item(self, cart_id: int, item_id: int) -> Optional[CartItem]:
        """Retrieve a specific item in a cart."""
        stmt = (
            select(CartItem)
            .where(CartItem.id == item_id, CartItem.cart_id == cart_id)
            .options(selectinload(CartItem.product))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def find_item_by_product(self, cart_id: int, product_id: int) -> Optional[CartItem]:
        """Find an existing cart line item by product ID."""
        stmt = (
            select(CartItem)
            .where(CartItem.cart_id == cart_id, CartItem.product_id == product_id)
            .options(selectinload(CartItem.product))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def add_item(
        self, cart_id: int, product_id: int, quantity: int, unit_price: Decimal
    ) -> CartItem:
        """Add new product item to cart."""
        item = CartItem(
            cart_id=cart_id,
            product_id=product_id,
            quantity=quantity,
            unit_price=unit_price,
        )
        self.session.add(item)
        await self.session.flush()
        await self.session.refresh(item)
        return item

    async def update_item_quantity(self, item: CartItem, new_quantity: int) -> CartItem:
        """Update line item quantity."""
        item.quantity = new_quantity
        await self.session.flush()
        await self.session.refresh(item)
        return item

    async def delete_item(self, item: CartItem) -> None:
        """Remove line item from cart."""
        await self.session.delete(item)
        await self.session.flush()

    async def update_coupon(self, cart: Cart, coupon_code: Optional[str]) -> Cart:
        """Attach or clear coupon code on cart."""
        cart.applied_coupon_code = coupon_code
        await self.session.flush()
        await self.session.refresh(cart)
        return cart
