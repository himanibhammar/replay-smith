"""Shopping cart business logic."""

from decimal import Decimal
from typing import Optional
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.cart import Cart, CartItem
from demo_shop.repositories.cart_repo import CartRepository
from demo_shop.repositories.coupon_repo import CouponRepository
from demo_shop.repositories.product_repo import ProductRepository
from demo_shop.schemas.cart import CartItemResponse, CartResponse
from demo_shop.services import coupon_rules


class CartService:
    """Orchestrates stateful shopping cart mutations and calculations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.cart_repo = CartRepository(session)
        self.product_repo = ProductRepository(session)
        self.coupon_repo = CouponRepository(session)

    async def get_or_create_active_cart(self, user_id: int, session_id: Optional[str] = None) -> Cart:
        """Retrieve existing active cart or initialize a fresh one, binding it to the caller's login session when it has none yet."""
        cart = await self.cart_repo.get_active_cart_for_user(user_id)
        if not cart:
            cart = await self.cart_repo.create_cart(user_id)
        if session_id and not cart.session_id:
            await self.cart_repo.set_session(cart, session_id)
        return cart

    @staticmethod
    def _subtotal(cart: Cart) -> Decimal:
        return sum(((i.unit_price * i.quantity).quantize(Decimal("0.01")) for i in cart.items), Decimal("0.00"))

    async def _revalidate_coupon(self, cart: Cart) -> None:
        """Drop the applied coupon when the edited cart no longer meets its minimum purchase."""
        if not cart.applied_coupon_code:
            return
        coupon = await self.coupon_repo.get_by_code(cart.applied_coupon_code)
        if coupon is None or not coupon_rules.still_qualifies(coupon, self._subtotal(cart)):
            await self.cart_repo.update_coupon(cart, None)

    def format_cart_response(self, cart: Cart) -> CartResponse:
        """Convert Cart entity to structured API response with computed subtotal."""
        items_dto = []
        subtotal = Decimal("0.00")
        total_quantity = 0

        for item in cart.items:
            item_total = (item.unit_price * item.quantity).quantize(Decimal("0.01"))
            subtotal += item_total
            total_quantity += item.quantity
            items_dto.append(
                CartItemResponse(
                    id=item.id,
                    product_id=item.product_id,
                    product_name=item.product.name if item.product else f"Product #{item.product_id}",
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    total_price=item_total,
                )
            )

        return CartResponse(
            id=cart.id,
            user_id=cart.user_id,
            status=cart.status,
            applied_coupon_code=cart.applied_coupon_code,
            shipping_method=cart.shipping_method,
            loyalty_points_redeemed=cart.loyalty_points_redeemed,
            items=items_dto,
            item_count=total_quantity,
            subtotal=subtotal.quantize(Decimal("0.01")),
            created_at=cart.created_at,
            updated_at=cart.updated_at,
        )

    async def get_user_cart(self, user_id: int) -> CartResponse:
        """Fetch current user's active shopping cart."""
        cart = await self.get_or_create_active_cart(user_id)
        return self.format_cart_response(cart)

    async def add_item_to_cart(self, user_id: int, product_id: int, quantity: int, session_id: Optional[str] = None) -> CartResponse:
        """Add product to shopping cart with inventory stock validation."""
        product = await self.product_repo.get_by_id(product_id)
        if not product or not product.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product with ID {product_id} not found or inactive.",
            )

        cart = await self.get_or_create_active_cart(user_id, session_id)
        existing_item = await self.cart_repo.find_item_by_product(cart.id, product_id)

        target_quantity = quantity if not existing_item else existing_item.quantity + quantity
        if target_quantity > product.stock_quantity:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Insufficient stock for '{product.name}'. "
                    f"Requested {target_quantity}, available {product.stock_quantity}."
                ),
            )

        if existing_item:
            await self.cart_repo.update_item_quantity(existing_item, target_quantity)
        else:
            await self.cart_repo.add_item(
                cart_id=cart.id,
                product_id=product_id,
                quantity=quantity,
                unit_price=product.price,
            )

        self.session.expire(cart, ["items"])
        updated_cart = await self.cart_repo.get_active_cart_for_user(user_id)
        return self.format_cart_response(updated_cart)

    async def update_item_quantity(self, user_id: int, item_id: int, new_quantity: int) -> CartResponse:
        """Update quantity of an existing line item in cart."""
        cart = await self.get_or_create_active_cart(user_id)
        item = await self.cart_repo.get_cart_item(cart.id, item_id)
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Cart item with ID {item_id} not found in user cart.",
            )

        product = await self.product_repo.get_by_id(item.product_id)
        if not product or not product.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Associated product is no longer active.",
            )

        if new_quantity > product.stock_quantity:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Insufficient stock for '{product.name}'. Available: {product.stock_quantity}.",
            )

        await self.cart_repo.update_item_quantity(item, new_quantity)
        self.session.expire(cart, ["items"])
        updated_cart = await self.cart_repo.get_active_cart_for_user(user_id)
        await self._revalidate_coupon(updated_cart)
        return self.format_cart_response(updated_cart)

    async def remove_item_from_cart(self, user_id: int, item_id: int) -> CartResponse:
        """Remove line item from active cart."""
        cart = await self.get_or_create_active_cart(user_id)
        item = await self.cart_repo.get_cart_item(cart.id, item_id)
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Cart item with ID {item_id} not found in user cart.",
            )

        await self.cart_repo.delete_item(item)
        self.session.expire(cart, ["items"])
        updated_cart = await self.cart_repo.get_active_cart_for_user(user_id)
        await self._revalidate_coupon(updated_cart)
        return self.format_cart_response(updated_cart)

