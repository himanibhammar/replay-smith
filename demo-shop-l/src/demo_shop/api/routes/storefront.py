"""Delivery, loyalty, returns, session refresh and administrator reporting routes."""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.api.dependencies import get_current_admin, get_current_user, get_session_id
from demo_shop.database import get_db
from demo_shop.models.user import User
from demo_shop.repositories.cart_repo import CartRepository
from demo_shop.schemas.common import APIResponse
from demo_shop.schemas.storefront import (
    LoyaltyBalanceResponse,
    LoyaltyRedeemRequest,
    ReturnCreateRequest,
    ReturnResponse,
    ShippingQuoteResponse,
    ShippingSelectRequest,
    StockAdjustRequest,
    TokenRefreshResponse,
)
from demo_shop.config import get_settings
from demo_shop.services.audit_service import AuditService
from demo_shop.services.auth_service import create_access_token
from demo_shop.services.cart_service import CartService
from demo_shop.services.inventory_service import InventoryService
from demo_shop.services.loyalty_service import LoyaltyService
from demo_shop.services.report_service import ReportService
from demo_shop.services.returns_service import ReturnsService
from demo_shop.services.session_service import SessionService
from demo_shop.services.shipping_service import ShippingService

router = APIRouter(tags=["Storefront"])


@router.post("/auth/refresh", response_model=APIResponse[TokenRefreshResponse], summary="Refresh Access Token")
async def refresh_token(
    current_user: User = Depends(get_current_user),
    sid: Optional[str] = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[TokenRefreshResponse]:
    """Issue a new token on a fresh session; the user's active carts move to the new session."""
    if not sid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Token has no session to refresh.")
    new_sid = await SessionService(db).rotate(current_user.id, sid)
    token = create_access_token(current_user.id, current_user.email, current_user.is_admin, sid=new_sid)
    return APIResponse(status="success", message="Token refreshed.", data=TokenRefreshResponse(access_token=token))


@router.get("/shipping/quote", response_model=APIResponse[ShippingQuoteResponse], summary="Delivery Options for the Cart")
async def shipping_quote(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> APIResponse[ShippingQuoteResponse]:
    cart = await CartService(db).get_or_create_active_cart(current_user.id)
    view = CartService(db).format_cart_response(cart)
    options = ShippingService().options(view.subtotal, view.item_count)
    return APIResponse(status="success", message="Delivery options.", data=ShippingQuoteResponse(selected=cart.shipping_method, options=options))


@router.put("/cart/shipping", response_model=APIResponse[ShippingQuoteResponse], summary="Select Delivery Method")
async def select_shipping(
    req: ShippingSelectRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> APIResponse[ShippingQuoteResponse]:
    method = ShippingService.validate_method(req.method)
    service = CartService(db)
    cart = await service.get_or_create_active_cart(current_user.id)
    await CartRepository(db).set_shipping_method(cart, method)
    view = service.format_cart_response(cart)
    return APIResponse(status="success", message="Delivery method saved.",
                       data=ShippingQuoteResponse(selected=method, options=ShippingService().options(view.subtotal, view.item_count)))


@router.get("/loyalty", response_model=APIResponse[LoyaltyBalanceResponse], summary="Loyalty Points Balance")
async def loyalty_balance(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> APIResponse[LoyaltyBalanceResponse]:
    cart = await CartService(db).get_or_create_active_cart(current_user.id)
    loyalty = LoyaltyService(db)
    data = LoyaltyBalanceResponse(balance=await loyalty.balance(current_user.id), redeemed_on_cart=cart.loyalty_points_redeemed,
                                  value_per_point=get_settings().loyalty_point_value)
    return APIResponse(status="success", message="Loyalty balance.", data=data)


@router.post("/loyalty/redeem", response_model=APIResponse[LoyaltyBalanceResponse], summary="Redeem Points on the Cart")
async def loyalty_redeem(
    req: LoyaltyRedeemRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> APIResponse[LoyaltyBalanceResponse]:
    service = CartService(db)
    cart = await service.get_or_create_active_cart(current_user.id)
    loyalty = LoyaltyService(db)
    await loyalty.check_redeemable(current_user.id, req.points, service.format_cart_response(cart).subtotal)
    await CartRepository(db).set_loyalty_points(cart, req.points)
    data = LoyaltyBalanceResponse(balance=await loyalty.balance(current_user.id), redeemed_on_cart=req.points, value_per_point=get_settings().loyalty_point_value)
    return APIResponse(status="success", message="Redemption saved.", data=data)


@router.post("/returns", response_model=APIResponse[ReturnResponse], status_code=status.HTTP_201_CREATED, summary="Return Purchased Items")
async def create_return(
    req: ReturnCreateRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> APIResponse[ReturnResponse]:
    row = await ReturnsService(db).request_return(current_user.id, req.order_id, req.product_id, req.quantity)
    return APIResponse(status="success", message="Return recorded.", data=ReturnResponse.model_validate(row))


@router.get("/returns", response_model=APIResponse[List[ReturnResponse]], summary="My Returns")
async def list_returns(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> APIResponse[List[ReturnResponse]]:
    rows = await ReturnsService(db).list_returns(current_user.id)
    return APIResponse(status="success", message="Returns.", data=[ReturnResponse.model_validate(r) for r in rows])


@router.get("/admin/reports/sales", response_model=APIResponse[Dict[str, Any]], summary="Sales Summary")
async def sales_report(admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)) -> APIResponse[Dict[str, Any]]:
    reports = ReportService(db)
    return APIResponse(status="success", message="Sales summary.", data={**await reports.sales_summary(), "top_products": await reports.top_products()})


@router.post("/admin/inventory/{product_id}/adjust", response_model=APIResponse[Dict[str, int]], summary="Adjust Stock")
async def adjust_stock(
    product_id: int, req: StockAdjustRequest, admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)
) -> APIResponse[Dict[str, int]]:
    stock = await InventoryService(db).adjust(product_id, req.delta, admin.id, req.reason)
    return APIResponse(status="success", message="Stock adjusted.", data={"stock_quantity": stock})


@router.get("/admin/audit", response_model=APIResponse[List[Dict[str, Any]]], summary="Recent Audit Entries")
async def audit_log(admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)) -> APIResponse[List[Dict[str, Any]]]:
    rows = await AuditService(db).recent()
    return APIResponse(status="success", message="Audit entries.",
                       data=[{"id": r.id, "actor_id": r.actor_id, "action": r.action, "entity": r.entity, "entity_id": r.entity_id, "detail": r.detail} for r in rows])
