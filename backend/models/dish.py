"""Dish database model."""
import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, Boolean, JSON, Float, Text, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from backend.database.database import Base


class Dish(Base):
    """Dish model."""
    __tablename__ = "dishes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_id = Column(String(100), unique=True, nullable=False, index=True)
    restaurant_id = Column(UUID(as_uuid=True), ForeignKey("restaurants.id"), nullable=False)
    name = Column(String(255), nullable=False)
    description = Column(Text)
    price = Column(Float, nullable=False)
    cuisine = Column(String(100))
    diet_type = Column(String(20), default="nonveg")  # veg, nonveg, jain, eggetarian
    is_jain_friendly = Column(Boolean, default=False)
    spice_level = Column(String(20), default="medium")  # mild, medium, spicy, very_spicy
    allergens = Column(JSON, default=list)  # ["peanuts", "dairy", "gluten", ...]
    preparation_time = Column(Integer, default=15)  # minutes
    rating = Column(Float, default=0.0)
    rating_count = Column(Integer, default=0)
    is_available = Column(Boolean, default=True)
    image_url = Column(String(500))
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    restaurant = relationship("Restaurant", back_populates="dishes")
    order_items = relationship("OrderItem", back_populates="dish")

    __table_args__ = (
        Index('idx_dish_restaurant_spice', 'restaurant_id', 'spice_level'),
        Index('idx_dish_price', 'price'),
        Index('idx_dish_rating', 'rating'),
    )