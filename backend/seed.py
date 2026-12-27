"""Reproducible, transactional dataset import."""
import json
from pathlib import Path
from sqlalchemy import select
from .db import Base, engine, Session, Restaurant, Dish

DATA = Path(__file__).resolve().parent.parent / "twiggy_genie_v1"
def seed():
    restaurants = json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
    for rows in (restaurants, dishes):
        if len({x["id"] for x in rows}) != len(rows):
            raise ValueError("Duplicate dataset IDs")
    Base.metadata.create_all(engine)
    with Session.begin() as db:
        existing = {r.external_id: r for r in db.scalars(select(Restaurant))}
        for row in restaurants:
            r = existing.get(row["id"])
            if r is None:
                r = Restaurant(external_id=row["id"])
                db.add(r)
                existing[row["id"]] = r
            for key in ("name", "city", "cuisine", "description", "rating", "open_hours", "is_open", "price_band"):
                setattr(r, key, row.get(key, "" if key == "description" else None))
            r.latitude, r.longitude = row.get("lat"), row.get("lng")
        db.flush()
        known = {d.external_id: d for d in db.scalars(select(Dish))}
        for row in dishes:
            d = known.get(row["id"])
            if d is None:
                d = Dish(external_id=row["id"])
                db.add(d)
            d.restaurant_id = existing[row["restaurant_id"]].id
            for key in ("name", "veg_type", "jain_friendly", "spice_level", "price", "prep_minutes", "rating"):
                setattr(d, key, row[key])
            d.allergens = row.get("allergens")
    print(f"Imported {len(restaurants)} restaurants and {len(dishes)} dishes")
if __name__ == "__main__":
    seed()
