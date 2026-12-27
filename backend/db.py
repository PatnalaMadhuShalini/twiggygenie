"""Database schema and session management."""
import os
import uuid
from datetime import datetime, timezone
from sqlalchemy import create_engine, String, Integer, Float, Boolean, ForeignKey, JSON, DateTime, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, mapped_column, sessionmaker
from dotenv import load_dotenv

load_dotenv()
def uid():
    return str(uuid.uuid4())
def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)

class Base(DeclarativeBase):
    pass
class Entity:
    id = mapped_column(String(36), primary_key=True, default=uid)

class User(Entity, Base):
    __tablename__ = "users"
    email = mapped_column(String(254), unique=True, nullable=False)
    password_hash = mapped_column(String(255), nullable=False)
class Profile(Entity, Base):
    __tablename__ = "user_profiles"
    user_id = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    city = mapped_column(String(80), default="Bengaluru")
class Preference(Entity, Base):
    __tablename__ = "user_preferences"
    user_id = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    diet = mapped_column(String(20), default="veg")
    allergens = mapped_column(JSON, default=list)
    budget = mapped_column(Float, default=500)
class Address(Entity, Base):
    __tablename__ = "addresses"
    user_id = mapped_column(ForeignKey("users.id"), index=True)
    label = mapped_column(String(80))
    address = mapped_column(String(500))
    city = mapped_column(String(80))
    latitude = mapped_column(Float, nullable=True)
    longitude = mapped_column(Float, nullable=True)
    is_default = mapped_column(Boolean, default=False)
class Restaurant(Entity, Base):
    __tablename__ = "restaurants"
    external_id = mapped_column(String(20), unique=True, index=True)
    name = mapped_column(String(200))
    city = mapped_column(String(80), index=True)
    cuisine = mapped_column(String(100), index=True)
    description = mapped_column(String(2000), default="")
    latitude = mapped_column(Float, nullable=True)
    longitude = mapped_column(Float, nullable=True)
    rating = mapped_column(Float)
    open_hours = mapped_column(String(80))
    is_open = mapped_column(Boolean, default=True)
    price_band = mapped_column(Integer)
class Dish(Entity, Base):
    __tablename__ = "dishes"
    external_id = mapped_column(String(20), unique=True, index=True)
    restaurant_id = mapped_column(ForeignKey("restaurants.id"), index=True)
    name = mapped_column(String(200))
    veg_type = mapped_column(String(20))
    jain_friendly = mapped_column(Boolean)
    spice_level = mapped_column(Integer)
    allergens = mapped_column(JSON, nullable=True)
    price = mapped_column(Float)
    prep_minutes = mapped_column(Integer)
    rating = mapped_column(Float)
class Cart(Entity, Base):
    __tablename__ = "carts"
    user_id = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    version = mapped_column(Integer, default=0)
class CartItem(Entity, Base):
    __tablename__ = "cart_items"
    cart_id = mapped_column(ForeignKey("carts.id"), index=True)
    dish_id = mapped_column(ForeignKey("dishes.id"))
    quantity = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("cart_id", "dish_id"),)
class Confirmation(Entity, Base):
    __tablename__ = "order_confirmations"
    user_id = mapped_column(ForeignKey("users.id"), index=True)
    cart_id = mapped_column(ForeignKey("carts.id"))
    snapshot = mapped_column(String(64))
    expires_at = mapped_column(DateTime)
    used = mapped_column(Boolean, default=False)
class Order(Entity, Base):
    __tablename__ = "orders"
    user_id = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id = mapped_column(ForeignKey("restaurants.id"))
    confirmation_id = mapped_column(ForeignKey("order_confirmations.id"), unique=True)
    status = mapped_column(String(30))
    total = mapped_column(Float)
    eta = mapped_column(Integer)
    created_at = mapped_column(DateTime, default=now)
class OrderItem(Entity, Base):
    __tablename__ = "order_items"
    order_id = mapped_column(ForeignKey("orders.id"), index=True)
    dish_id = mapped_column(ForeignKey("dishes.id"))
    name = mapped_column(String(200))
    quantity = mapped_column(Integer)
    price = mapped_column(Float)
class StatusEvent(Entity, Base):
    __tablename__ = "order_status_events"
    order_id = mapped_column(ForeignKey("orders.id"), index=True)
    status = mapped_column(String(30))
    created_at = mapped_column(DateTime, default=now)

url = os.getenv("DATABASE_URL", "sqlite:///./twiggy.db")
if url.startswith("postgres://"):
    url = "postgresql+psycopg://" + url[len("postgres://"):]
elif url.startswith("postgresql://"):
    url = "postgresql+psycopg://" + url[len("postgresql://"):]
engine = create_engine(url, pool_pre_ping=True, connect_args={"check_same_thread": False, "timeout": 30} if url.startswith("sqlite") else {})
Session = sessionmaker(engine, expire_on_commit=False)
