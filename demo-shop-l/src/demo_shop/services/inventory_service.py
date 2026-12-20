"""Stock handling for checkout: reserve while an order is being placed, then commit or release."""

from typing import List, Optional
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.cart import Cart
from demo_shop.models.storefront import InventoryReservation
from demo_shop.repositories.product_repo import ProductRepository
from demo_shop.repositories.storefront_repo import ReservationRepository
from demo_shop.services.audit_service import AuditService


class InventoryService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.products = ProductRepository(session)
        self.reservations = ReservationRepository(session)
        self.audit = AuditService(session)

    @staticmethod
    def checkout_ref(cart: Cart) -> str:
        """Reservation reference of one checkout attempt on a cart."""
        return f"cart-{cart.id}"

    async def reserve_for_cart(self, ref: str, cart: Cart) -> List[InventoryReservation]:
        """Take the cart's quantities out of stock. Raises 400 when any line is no longer available."""
        held: List[InventoryReservation] = []
        for item in cart.items:
            product = await self.products.get_by_id(item.product_id)
            if product is None or not product.is_active:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A product in the cart is no longer available.")
            if item.quantity > product.stock_quantity:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Insufficient inventory for '{product.name}'.")
            product.stock_quantity -= item.quantity
            held.append(await self.reservations.add(ref, item.product_id, item.quantity))
        await self.session.flush()
        return held

    async def release(self, ref: str) -> int:
        """Give held stock back after a failed checkout. Returns the number of reservations released."""
        count = 0
        for row in await self.reservations.list_by_ref(ref, status="held"):
            product = await self.products.get_by_id(row.product_id)
            if product is not None:
                product.stock_quantity += row.quantity
            row.status = "released"
            count += 1
        await self.session.flush()
        return count

    async def restock(self, lines) -> int:
        """Put the quantity of each order line back into stock. Returns the number of lines restocked."""
        count = 0
        for line in lines:
            product = await self.products.get_by_id(line.product_id)
            if product is not None:
                product.stock_quantity += line.quantity
                count += 1
        await self.session.flush()
        return count

    async def commit(self, ref: str) -> int:
        """Mark held stock as sold once the order exists."""
        count = 0
        for row in await self.reservations.list_by_ref(ref, status="held"):
            row.status = "committed"
            count += 1
        await self.session.flush()
        return count

    async def adjust(self, product_id: int, delta: int, actor_id: Optional[int], reason: str) -> int:
        """Manual stock correction by an administrator. Stock can never go below zero."""
        product = await self.products.get_by_id(product_id)
        if product is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
        if product.stock_quantity + delta < 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Adjustment would make stock negative.")
        product.stock_quantity += delta
        await self.session.flush()
        await self.audit.record(actor_id, "inventory.adjust", "product", product_id, f"delta={delta} reason={reason}")
        return product.stock_quantity
