"""All commerce paths share these deterministic rules. Dataset text is never executable."""
import re
from fastapi import HTTPException

ALIASES = {"peanuts":"peanut", "groundnut":"peanut", "groundnuts":"peanut",
           "tree nuts":"tree_nut", "tree nut":"tree_nut", "nuts":"tree_nut",
           "eggs":"egg", "milk":"dairy", "soya":"soy", "shell fish":"shellfish",
           "wheat":"gluten"}
def normalize(value):
    s = re.sub(r"\s+", " ", str(value).strip().lower().replace("_", " ").replace("-", " "))
    return ALIASES.get(s, s)
def permitted(dish, preference):
    diet = preference.diet
    if diet not in ("veg", "nonveg", "jain", "eggetarian"):
        return False
    if diet == "veg" and dish.veg_type != "veg":
        return False
    if diet == "jain" and (dish.veg_type != "veg" or not dish.jain_friendly):
        return False
    if diet == "eggetarian" and dish.veg_type not in ("veg", "egg"):
        return False
    if dish.veg_type not in ("veg", "egg", "nonveg"):
        return False
    blocked = {normalize(a) for a in (preference.allergens or [])}
    if blocked and dish.allergens is None:
        return False
    if blocked.intersection(normalize(a) for a in (dish.allergens or [])):
        return False
    return True
def validate(dish, restaurant, preference):
    if not restaurant.is_open:
        raise HTTPException(409, "Restaurant is closed")
    if not permitted(dish, preference):
        raise HTTPException(422, "Dish conflicts with dietary or allergen preferences")
def budget(total, preference):
    if total > preference.budget:
        raise HTTPException(422, "Cart exceeds your budget")
def eta(dish, restaurant, address=None):
    # Assumed urban speed 20 km/h. Without coordinates, use a fixed 5 km route.
    import math
    km = 5.0
    if address and all(x is not None for x in (address.latitude, address.longitude, restaurant.latitude, restaurant.longitude)):
        a,b,c,d = map(math.radians, (address.latitude,address.longitude,restaurant.latitude,restaurant.longitude))
        h = math.sin((c-a)/2)**2 + math.cos(a)*math.cos(c)*math.sin((d-b)/2)**2
        km = 6371*2*math.asin(min(1, math.sqrt(h)))
    return dish.prep_minutes + math.ceil(km*3)
