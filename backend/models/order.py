"""Order-related database models."""
import uuid
from datetime import datetime, timedelta
from sqlalchemy import Column, String, Integer, DateTime, Boolean, JSON, Float, Text, Enum, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from backend.database.database import Base
import enum


class OrderStatus(str, enum.Enum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class Order(Base):
    """Order model."""
    __tablename__ = "orders"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    restaurant_id = Column(UUID(as_uuid=True), ForeignKey("restaurants.id"), nullable=False)
    order_number = Column(String(50), unique=True, nullable=False, index=True)
    status = Column(String(20), default=OrderStatus.PLACED)
    subtotal_amount = Column(Float, default=0.0)
    delivery_fee = Column(Float, default=0.0)
    taxes = Column(Float, default=0.0)
    total_amount = Column(Float, default=0.0)
    estimated_delivery_time = Column(Integer, default=30)  # minutes
    actual_delivery_time = Column(Integer, nullable=True)
    delivery_address_id = Column(UUID(as_uuid=True), ForeignKey("addresses.id"))
    special_instructions = Column(Text)
    placed_at = Column(DateTime, default=datetime.utcnow)
    accepted_at = Column(DateTime, nullable=True)
    preparing_at = Column(DateTime, nullable=True)
    out_for_delivery_at = Column(DateTime, nullable=True)
    delivered_at = Column(DateTime, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    cancelled_reason = Column(String(500))
    confirmation_id_used = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    user = relationship("User", back_populates="orders")
    restaurant = relationship("Restaurant")
    order_items = relationship("OrderItem", back_populates="order")
    status_events = relationship("OrderStatusEvent", back_populates="order")

    __table_args__ = (
        Index('idx_order_user_status', 'user_id', 'status'),
        Index('idx_order_restaurant', 'restaurant_id'),
        Index('idx_order_placed_at', 'placed_at'),
    )


class OrderItem(Base):
    """Order item model."""
    __tablename__ = "order_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id = Column(UUID(as_uuid=True), ForeignKey("orders.id"), nullable=False)
    dish_id = Column(UUID(as_uuid=True), ForeignKey("dishes.id"), nullable=False)
    quantity = Column(Integer, default=1)
    price_at_order = Column(Float, nullable=False)
    special_instructions = Column(String(500))

    order = relationship("Order", back_populates="order_items")
    dish = relationship("Dish", back_populates="order_items")


class OrderConfirmation(Base):
    """Order confirmation model for secure order placement."""
    __tablename__ = "order_confirmations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    confirmation_id = Column(String(100), unique=True, nullable=False, index=True)
    cart_snapshot = Column(JSON, nullable=False)
    total_amount = Column(Float, nullable=False)
    restaurant_id = Column(UUID(as_uuid=True), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    is_valid = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User")

    __table_args__ = (
        Index('idx_confirmation_id', 'confirmation_id'),
        Index('idx_confirmation_user', 'user_id'),
        Index('idx_confirmation_expires', 'expires_at'),
    )

    def is_expired(self):
        """Check if confirmation has expired."""
        return datetime.utcnow() > self.expires_at

    def mark_used(self):
        """Mark confirmation as used."""
        self.is_valid = False
        self.used_at = datetime.utcnow()


class OrderStatusEvent(Base):
    """Order status event model for tracking lifecycle."""
    __tablename__ = "order_status_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id = Column(UUID(as_uuid=True), ForeignKey("orders.id"), nullable=False)
    status = Column(String(20), nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow)
    created_by = Column(String(50))  # system, restaurant, delivery_partner
    notes = Column(String(500))

    order = relationship("Order", back_populates="status_events")

    __table_args__ = (
        Index('idx_status_event_order', 'order_id'),
        Index('idx_status_event_status', 'status'),
    )