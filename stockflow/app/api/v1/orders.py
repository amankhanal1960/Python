from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app import models, schemas
from app.database import get_db
from app.services.auth_services import get_current_user
from app.services.checkout_service import build_order_response, process_checkout
from app.schemas import order

router = APIRouter(prefix="/orders", tags=["Orders & Checkout"])


@router.post(
    "/checkout",
    response_model=order.OrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def checkout(
    idempotency_key: str = Header(..., min_length=8, max_length=128),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    return process_checkout(
        user_id=current_user.id, idempotency_key=idempotency_key, db=db
    )


@router.get("/", response_model=list[schemas.order.OrderResponse])
def list_my_ordedrs(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    orders = (
        db.query(models.Order)
        .filter(models.ORder.user_id == current_user.id)
        .order_by(models.Order.created_at.desc())
        .all()
    )
    return [build_order_response(o, db) for o in orders]
