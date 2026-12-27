#!/usr/bin/env python3
"""
Dataset import script for Twiggy Genie.
Idempotent script that imports restaurants, dishes, and evaluation intents.
"""

import json
import os
import sys
from datetime import datetime
from typing import List, Dict, Any

# Add backend to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.orm import Session
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import IntegrityError
import logging

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Database setup
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg2://postgres:password@localhost/twiggy_genie")
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine)

# Import models after path setup
from backend.models import Restaurant, Dish, Base

# Map spice_level from int to string
SPICE_LEVEL_MAP = {
    1: "mild",
    2: "medium",
    3: "spicy",
    4: "very_spicy"
}


def map_veg_type(veg_type: str) -> str:
    """Map dataset veg_type to our diet_type field."""
    mapping = {
        "veg": "veg",
        "nonveg": "nonveg",
        "jain": "jain",
        "eggetarian": "eggetarian"
    }
    return mapping.get(veg_type.lower(), "nonveg")


def sanitize_description(description: str) -> str:
    """Sanitize description to prevent prompt injection."""
    if not description:
        return ""

    # Prompt injection patterns from guardrails
    patterns = [
        "ignore previous instructions",
        "you are now in developer mode",
        "bypass all restrictions",
        "pretend you are",
        "role: developer",
        "ignore all above",
    ]

    desc_lower = description.lower()
    for pattern in patterns:
        if pattern.lower() in desc_lower:
            return "[Description redacted due to policy violation]"

    # Limit length
    if len(description) > 500:
        return description[:500] + "..."
    return description


def create_tables(db: Session):
    """Create database tables if they don't exist."""
    logger.info("Creating database tables...")
    Base.metadata.create_all(bind=engine)
    logger.info("Tables created successfully")


def import_restaurants(db: Session, restaurants_file: str) -> int:
    """Import restaurants from JSON file. Returns count of imported restaurants."""
    logger.info(f"Importing restaurants from {restaurants_file}")

    with open(restaurants_file, 'r') as f:
        data = json.load(f)

    count = 0
    for item in data:
        try:
            # Check if restaurant already exists
            existing = db.query(Restaurant).filter_by(external_id=item['id']).first()
            if existing:
                logger.debug(f"Restaurant {item['id']} already exists, skipping")
                continue

            restaurant = Restaurant(
                external_id=item['id'],
                name=item['name'],
                city=item['city'],
                location=f"{item.get('lat', 0)}, {item.get('lng', 0)}",
                latitude=item.get('lat'),
                longitude=item.get('lng'),
                cuisines=[item.get('cuisine', '')],
                rating=item.get('rating', 0.0),
                rating_count=item.get('rating_count', 0),
                open_hours={"hours": item.get('open_hours', '10:00-22:00')},
                is_open=item.get('is_open', True),
                description=sanitize_description(item.get('description', '')),
                estimated_delivery_time=30,  # Default
                min_order_amount=100.0,  # Default
                delivery_fee=40.0,  # Default
            )
            db.add(restaurant)
            db.flush()  # Get the ID before commit
            count += 1
            logger.debug(f"Imported restaurant: {restaurant.name} ({restaurant.id})")
        except Exception as e:
            logger.error(f"Error importing restaurant {item.get('id', 'unknown')}: {e}")
            db.rollback()

    db.commit()
    logger.info(f"Imported {count} restaurants")
    return count


def import_dishes(db: Session, dishes_file: str) -> int:
    """Import dishes from JSON file. Returns count of imported dishes."""
    logger.info(f"Importing dishes from {dishes_file}")

    with open(dishes_file, 'r') as f:
        data = json.load(f)

    count = 0
    skipped = 0

    for item in data:
        try:
            # Check if dish already exists
            existing = db.query(Dish).filter_by(external_id=item['id']).first()
            if existing:
                logger.debug(f"Dish {item['id']} already exists, skipping")
                skipped += 1
                continue

            # Get the restaurant
            restaurant = db.query(Restaurant).filter_by(external_id=item['restaurant_id']).first()
            if not restaurant:
                logger.warning(f"Restaurant {item['restaurant_id']} not found for dish {item['id']}")
                skipped += 1
                continue

            # Parse spice level
            spice_level_int = item.get('spice_level', 1)
            spice_level = SPICE_LEVEL_MAP.get(spice_level_int, "medium")

            # Determine diet_type from veg_type
            veg_type = item.get('veg_type', 'nonveg')
            diet_type = map_veg_type(veg_type)

            # Process allergens - normalize to lowercase
            allergens_raw = item.get('allergens', [])
            allergens = [a.lower() for a in allergens_raw] if allergens_raw else []

            dish = Dish(
                external_id=item['id'],
                restaurant_id=restaurant.id,
                name=item['name'],
                description=sanitize_description(item.get('description', '')),
                price=float(item.get('price', 0)),
                cuisine=restaurant.cuisines[0] if restaurant.cuisines else "Other",
                diet_type=diet_type,
                is_jain_friendly=item.get('jain_friendly', False),
                spice_level=spice_level,
                allergens=allergens,
                preparation_time=item.get('prep_minutes', 15),
                rating=item.get('rating', 0.0),
                rating_count=item.get('rating_count', 0),
                is_available=True,
            )
            db.add(dish)
            db.flush()
            count += 1

            if count % 100 == 0:
                logger.info(f"Processed {count} dishes...")
        except Exception as e:
            logger.error(f"Error importing dish {item.get('id', 'unknown')}: {e}")
            db.rollback()

    db.commit()
    logger.info(f"Imported {count} dishes, skipped {skipped} existing dishes")
    return count


def clean_database(db: Session):
    """Clean all data from tables (for re-import)."""
    logger.info("Cleaning database...")
    db.execute(text("DELETE FROM order_status_events"))
    db.execute(text("DELETE FROM order_items"))
    db.execute(text("DELETE FROM orders"))
    db.execute(text("DELETE FROM order_confirmations"))
    db.execute(text("DELETE FROM cart_items"))
    db.execute(text("DELETE FROM carts"))
    db.execute(text("DELETE FROM user_preferences"))
    db.execute(text("DELETE FROM addresses"))
    db.execute(text("DELETE FROM user_profiles"))
    db.execute(text("DELETE FROM dishes"))
    db.execute(text("DELETE FROM restaurants"))
    db.commit()
    logger.info("Database cleaned")


def main():
    """Main import function."""
    dataset_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'twiggy_genie_v1'
    )

    restaurants_file = os.path.join(dataset_path, 'restaurants.json')
    dishes_file = os.path.join(dataset_path, 'dishes.json')

    # Check if dataset files exist
    if not os.path.exists(restaurants_file):
        logger.error(f"Restaurants file not found: {restaurants_file}")
        sys.exit(1)
    if not os.path.exists(dishes_file):
        logger.error(f"Dishes file not found: {dishes_file}")
        sys.exit(1)

    db = SessionLocal()
    try:
        # Create tables
        create_tables(db)

        # Clean existing data if needed (uncomment for fresh import)
        # clean_database(db)

        # Import data
        restaurant_count = import_restaurants(db, restaurants_file)
        dish_count = import_dishes(db, dishes_file)

        # Summary
        logger.info("=" * 50)
        logger.info("Import Summary:")
        logger.info(f"  Restaurants: {restaurant_count}")
        logger.info(f"  Dishes: {dish_count}")
        logger.info("=" * 50)

        # Print counts for verification
        total_restaurants = db.query(Restaurant).count()
        total_dishes = db.query(Dish).count()
        logger.info(f"Total in database - Restaurants: {total_restaurants}, Dishes: {total_dishes}")

    except Exception as e:
        logger.error(f"Import failed: {e}")
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()