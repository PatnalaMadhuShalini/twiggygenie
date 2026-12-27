"""Cart database models."""
import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, Boolean, JSON, Float, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from backend.database.database import Base


class Cart(Base):
    """Shopping cart model."""
    __tablename__ = "carts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, unique=True)
    restaurant_id = Column(UUID(as_uuid=True), ForeignKey("restaurants.id"), nullable=True)
    subtotal_amount = Column(Float, default=0.0)
    delivery_fee = Column(Float, default=0.0)
    taxes = Column(Float, default=0.0)
    total_amount = Column(Float, default=0.0)
    estimated_delivery_time = Column(Integer, default=30)  # minutes
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    user = relationship("User", back_populates="cart")
    restaurant = relationship("Restaurant")
    items = relationship("CartItem", back_populates="cart", cascade="all, delete-orphan")

    __table_args__ = (
        Index('idx_cart_user', 'user_id'),
    )

    def calculate_totals(self):
        """Calculate cart totals."""
        self.subtotal_amount = 0.0
        for item in self.items:
            self.subtotal_amount += item.quantity * item.price_at_add

        self.taxes = self.subtotal_amount * 0.05  # 5% tax
        self.total_amount = self.subtotal_amount + self.delivery_fee + self.taxes

        return {
            "subtotal": self.subtotal_amount,
            "delivery_fee": self.delivery_fee,
            "taxes": self.taxes,
            "total": self.total_amount
        }


class CartItem(Base):
    """Cart item model."""
    __tablename__ = "cart_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cart_id = Column(UUID(as_uuid=True), ForeignKey("carts.id"), nullable=False)
    dish_id = Column(UUID(as_uuid=True), ForeignKey("dishes.id"), nullable=False)
    quantity = Column(Integer, default=1)
    price_at_add = Column(Float, nullable=False)
    special_instructions = Column(String(500))
    added_at = Column(DateTime, default=datetime.utcnow)

    cart = relationship("Cart", back_populates="items")

    __table_args__ = (
        Index('idx_cart_item_cart', 'cart_id'),
    )