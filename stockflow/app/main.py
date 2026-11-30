from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from app.api.v1 import auth, cart, products

app = FastAPI(
    title="StockFlow E-Commerce API",
    description="High-concurency backend with inventory reservation and webhooks",
    version="1.0.0",
)

app.include_router(auth.router)
app.include_router(products.router)
app.include_router(cart.router)


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}
