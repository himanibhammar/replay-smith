"""Shopping cart business logic."""

from decimal import Decimal
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.cart import Cart, CartItem
from demo_shop.repositories.cart_repo import CartRepository
from demo_shop.repositories.product_repo import ProductRepository
from demo_shop.schemas.cart import CartItemResponse, CartResponse


class CartService:
    """Orchestrates stateful shopping cart mutations and calculations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.cart_repo = CartRepository(session)
        self.product_repo = ProductRepository(session)

    async def get_or_create_active_cart(self, user_id: int) -> Cart:
        """Retrieve existing active cart or initialize a fresh one."""
        cart = await self.cart_repo.get_active_cart_for_user(user_id)
        if not cart:
            cart = await self.cart_repo.create_cart(user_id)
        return cart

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

    async def add_item_to_cart(self, user_id: int, product_id: int, quantity: int) -> CartResponse:
        """Add product to shopping cart with inventory stock validation."""
        product = await self.product_repo.get_by_id(product_id)
        if not product or not product.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product with ID {product_id} not found or inactive.",
            )

        cart = await self.get_or_create_active_cart(user_id)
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
        return self.format_cart_response(updated_cart)

