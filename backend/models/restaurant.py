"""Restaurant database model."""
import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, Boolean, JSON, Float, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy import Index
from backend.database.database import Base


class Restaurant(Base):
    """Restaurant model."""
    __tablename__ = "restaurants"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_id = Column(String(100), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    city = Column(String(100), nullable=False, index=True)
    location = Column(String(500))
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    cuisines = Column(JSON, default=list)  # ["North Indian", "South Indian"]
    rating = Column(Float, default=0.0)
    rating_count = Column(Integer, default=0)
    open_hours = Column(JSON)  # {"0": "9:00-22:00", ...}
    is_open = Column(Boolean, default=True)
    description = Column(Text)
    logo_url = Column(String(500))
    cover_image_url = Column(String(500))
    estimated_delivery_time = Column(Integer, default=30)  # minutes
    min_order_amount = Column(Float, default=50.0)
    delivery_fee = Column(Float, default=40.0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    dishes = relationship("Dish", back_populates="restaurant")
    orders = relationship("Order", back_populates="restaurant")

    __table_args__ = (
        Index('idx_restaurant_city_rating', 'city', 'rating'),
    )