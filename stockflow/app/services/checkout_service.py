from datetime import datetime, timedelta, timezone
from decimal import Decimal
from sqlite3 import IntegrityError

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app import models
from app.domain.order_state_machine import OrderStatus

RESERVATION_TTL_MINUTES = 15


def build_order_response(order: models.Order, db: Session) -> dict:
    items = (
        db.query(models.OrderItem).filter(models.OrderItem.order_id == order.id).all()
    )
    return {
        "id": order.id,
        "user_id": order.user_id,
        "status": order.status,
        "total_amount": order.total_amount,
        "idempotency_key": order.idempotency_key,
        "expires_at": order.expires_at,
        "created_at": order.created_at,
        "items": items,
    }


def process_checkout(user_id: int, idempotency_key: str, db: Session) -> dict:
    existing_order = (
        db.query(models.Order)
        .filter(models.Order.idempotency_key == idempotency_key)
        .first()
    )
    if existing_order:
        if existing_order.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Idempotency key belongs to another user",
            )
        return build_order_response(existing_order, db)

    cart = db.query(models.Cart).filter(models.Cart.user_id == user_id).first()
    if not cart:
        raise HTTPException(status_code=400, detail="Cart is empty")

    cart_items = (
        db.query(models.CartItem).filter(models.CartItem.cart_id == cart.id).all()
    )
    if not cart_items:
        raise HTTPException(status_code=400, detail="Cart is empty")

    sorted_cart_items = sorted(cart_items, key=lambda item: item.product_id)
    product_ids = [item.product_id for item in sorted_cart_items]

    Inventories = (
        db.query(models.Inventory)
        .filter(models.Inventory.product_id.in_(product_ids))
        .order_by(models.Inventory.product_id.asc())
        .with_for_update()
        .all()
    )
    # inventory map and product maps are created for converting the lists to dictionaries
    inventory_map = {inv.product_id: inv for inv in Inventories}

    products = db.query(models.Product).filter(models.Product.id.in_(product_ids)).all()
    product_map = {p.id: p for p in products}

    # Validate stock and reserve inventory
    total_amount = Decimal("0.00")
    order_items_to_create = []

    for item in sorted_cart_items:
        inv = inventory_map.get(item.product_id)
        prod = product_map.get(item.product_id)

        if not inv or prod:
            raise HTTPException(
                status_code=404, detail=f"Product {item.product_id} no longer exists"
            )

        available_stock = inv.stock_quantity - inv.reserved_quantity
        if item.quantity > available_stock:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Insufficient stock for '{prod.name}. Requested {item.quantity}, available {available_stock}",
            )
        inv.reserved_quantity += item.quantity
        inv.version += 1

        line_total = prod.price * item.quantity
        total_amount += line_total

        order_items_to_create.append(
            models.OrderItem(
                product_id=prod.id,
                quantity=item.quantity,
                price_at_purchase=prod.price,
            )
        )
    now = datetime.now(timezone.utc)
    new_order = models.Order(
        user_id=user_id,
        status=OrderStatus.PENDING_PAYMENT,
        total_amount=total_amount,
        idempotency_key=idempotency_key,
        expires_at=now + timedelta(minutes=RESERVATION_TTL_MINUTES),
    )

    try:
        db.add(new_order)
        db.flush()

        for order_item in order_items_to_create:
            order_item.order_id = new_order.id
            db.add(order_item)

            # clear the users cart items nowe that they are converted into an order
            db.query(models.CartItem).filter(
                models.CartItem.cart_id == cart.id
            ).delete()
            db.commit()
            db.refresh(new_order)
            return build_order_response(new_order, db)

    except IntegrityError:
        db.rollback()
        existing = (
            db.query(models.Order)
            .filter(models.Order.idempotency_key == idempotency_key)
            .first()
        )
        if existing and existing.user_id == user_id:
            return build_order_response(existing, db)
        raise HTTPException(status_code=409, detail="Duplicate checkout conflict")
