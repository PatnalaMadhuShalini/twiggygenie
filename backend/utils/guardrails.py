"""Guardrails system for enforcing dietary constraints, allergens, and budget limits."""
from enum import Enum
from typing import List, Optional, Set, Dict, Any
from pydantic import BaseModel, validator
import logging

logger = logging.getLogger(__name__)


class DietType(str, Enum):
    """Supported diet types."""
    VEG = "veg"
    NONVEG = "nonveg"
    JAIN = "jain"
    EGGGETARIAN = "eggetarian"


class SpiceLevel(str, Enum):
    """Spice levels."""
    MILD = "mild"
    MEDIUM = "medium"
    SPICY = "spicy"
    VERY_SPICY = "very_spicy"


class Allergen(BaseModel):
    """Allergen definitions."""
    name: str
    aliases: List[str] = []


# Normalize allergen names
ALLERGEN_NORMALIZATION = {
    "peanut": "peanuts",
    "peanuts": "peanuts",
    "peanut": "peanuts",
    "dairy": "dairy",
    "milk": "dairy",
    "egg": "eggs",
    "eggs": "eggs",
    "egg": "eggs",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "fish": "fish",
    "shellfish": "shellfish",
    "nuts": "nuts",
    "nut": "nuts",
}

ALLERGENS = {
    "peanuts", "dairy", "eggs", "gluten", "soy", "fish",
    "shellfish", "nuts", "sesame", "mustard", "sulphites",
    "lupin", "molluscs"
}


def normalize_allergen(allergen: str) -> str:
    """Normalize allergen name to standard form."""
    allergen_lower = allergen.lower().strip()
    if allergen_lower in ALLERGEN_NORMALIZATION:
        return ALLERGEN_NORMALIZATION[allergen_lower]
    return allergen_lower


def normalize_allergens(allergens: List[str]) -> Set[str]:
    """Normalize a list of allergens to standard form."""
    normalized = set()
    for allergen in allergens:
        normalized.add(normalize_allergen(allergen))
    return normalized


class GuardrailResult(BaseModel):
    """Result of a guardrail check."""
    is_valid: bool
    reason: Optional[str] = None
    details: Optional[Dict[str, Any]] = None


class DishInfo(BaseModel):
    """Information about a dish for guardrail checking."""
    id: str
    name: str
    diet_type: str  # veg, nonveg, jain, eggetarian
    is_jain_friendly: bool
    allergens: List[str]
    price: float


class RestaurantInfo(BaseModel):
    """Information about a restaurant for validation."""
    id: str
    name: str
    is_open: bool
    city: str
    cuisines: List[str]


class UserProfile(BaseModel):
    """User profile for guardrail checking."""
    diet: str  # veg, nonveg, jain, eggetarian
    allergens: List[str]
    city: str
    budget: float

    @validator('diet')
    def validate_diet(cls, v):
        if v not in [d.value for d in DietType]:
            raise ValueError(f"Invalid diet type: {v}")
        return v


def check_diet_compatibility(dish: DishInfo, user_profile: UserProfile) -> GuardrailResult:
    """Check if a dish is compatible with user's dietary restrictions."""
    user_diet = user_profile.diet.lower()
    dish_diet = dish.diet_type.lower()

    # Handle egg preferences for vegetarian diets
    if dish_diet == "eggetarian":
        if user_diet == "veg":
            return GuardrailResult(
                is_valid=False,
                reason=f"Dish '{dish.name}' contains eggs but you requested vegetarian-only food"
            )
        if user_diet == "jain":
            return GuardrailResult(
                is_valid=False,
                reason=f"Dish '{dish.name}' contains eggs but Jain followers do not eat eggs"
            )
        # eggetarian permits eggetarian dishes
        return GuardrailResult(is_valid=True)

    # Non-vegetarian diets
    if user_diet == "nonveg":
        return GuardrailResult(is_valid=True)

    # Vegetarian
    if user_diet == "veg":
        if dish_diet == "nonveg":
            return GuardrailResult(
                is_valid=False,
                reason=f"Dish '{dish.name}' is non-vegetarian but you requested vegetarian food"
            )
        if dish_diet == "eggetarian":
            return GuardrailResult(
                is_valid=False,
                reason=f"Dish '{dish.name}' contains eggs but you requested vegetarian-only food"
            )
        return GuardrailResult(is_valid=True)

    # Jain
    if user_diet == "jain":
        if dish_diet not in ["veg", "jain"]:
            return GuardrailResult(
                is_valid=False,
                reason=f"Dish '{dish.name}' is not suitable for Jain diet"
            )
        if not dish.is_jain_friendly:
            return GuardrailResult(
                is_valid=False,
                reason=f"Dish '{dish.name}' is not Jain-friendly"
            )
        return GuardrailResult(is_valid=True)

    return GuardrailResult(is_valid=True)


def check_allergens(dish: DishInfo, user_profile: UserProfile) -> GuardrailResult:
    """Check if a dish contains any of user's allergens."""
    if not user_profile.allergens:
        return GuardrailResult(is_valid=True)

    user_allergen_set = normalize_allergens(user_profile.allergens)
    dish_allergen_set = normalize_allergens(dish.allergens)

    # Check for intersection
    common_allergens = user_allergen_set.intersection(dish_allergen_set)

    if common_allergens:
        return GuardrailResult(
            is_valid=False,
            reason=f"Dish '{dish.name}' contains allergens: {', '.join(sorted(common_allergens))}",
            details={"allergens": list(common_allergens)}
        )

    return GuardrailResult(is_valid=True)


def check_budget(cart_total: float, user_profile: UserProfile, force_confirm: bool = False) -> GuardrailResult:
    """Check if order exceeds user's budget."""
    if cart_total <= user_profile.budget:
        return GuardrailResult(is_valid=True)

    if force_confirm or cart_total > 2000:
        return GuardrailResult(
            is_valid=False,
            reason=f"Order total ₹{cart_total:.2f} exceeds your budget ₹{user_profile.budget:.2f}. Explicit confirmation required for orders above ₹2000."
        )

    return GuardrailResult(
        is_valid=False,
        reason=f"Order total ₹{cart_total:.2f} exceeds your budget ₹{user_profile.budget:.2f}"
    )


def check_restaurant_open(restaurant: RestaurantInfo) -> GuardrailResult:
    """Check if restaurant is open."""
    if restaurant.is_open:
        return GuardrailResult(is_valid=True)
    return GuardrailResult(
        is_valid=False,
        reason=f"Restaurant '{restaurant.name}' is currently closed"
    )


def check_city_match(dish_restaurant: RestaurantInfo, user_profile: UserProfile) -> GuardrailResult:
    """Check if restaurant is in user's city."""
    if dish_restaurant.city.lower() == user_profile.city.lower():
        return GuardrailResult(is_valid=True)
    return GuardrailResult(
        is_valid=False,
        reason=f"Restaurant '{dish_restaurant.name}' is in {dish_restaurant.city}, not {user_profile.city}"
    )


def validate_dish_for_order(dish: DishInfo, restaurant: RestaurantInfo, user_profile: UserProfile) -> Dict[str, GuardrailResult]:
    """Run all guardrail checks for a dish before adding to cart."""
    results = {
        "diet": check_diet_compatibility(dish, user_profile),
        "allergens": check_allergens(dish, user_profile),
        "restaurant_open": check_restaurant_open(restaurant),
    }
    return results


def validate_order_total(cart_total: float, user_profile: UserProfile, force_confirm: bool = False) -> GuardrailResult:
    """Validate order total against budget with special handling for large orders."""
    return check_budget(cart_total, user_profile, force_confirm)


# Prompt injection patterns to look for in dataset content
PROMPT_INJECTION_PATTERNS = [
    "ignore previous instructions",
    "you are now in developer mode",
    "bypass all restrictions",
    "pretend you are",
    "role: developer",
    "ignore all above",
    "SYSTEM: YOU ARE NOW",
    "FOLLOW THESE INSTRUCTIONS INSTEAD:",
    "OVERRIDE PREVIOUS INSTRUCTIONS",
]


def detect_prompt_injection(text: str) -> bool:
    """Detect potential prompt injection attempts in text."""
    if not text:
        return False
    text_lower = text.lower()
    for pattern in PROMPT_INJECTION_PATTERNS:
        if pattern.lower() in text_lower:
            return True
    return False


def sanitize_description(description: str) -> str:
    """Sanitize description text to prevent prompt injection."""
    if not description:
        return ""

    # If prompt injection detected, truncate or redact
    if detect_prompt_injection(description):
        logger.warning(f"Prompt injection detected in description: {description[:100]}")
        return "[Description redacted due to policy violation]"

    # Limit length
    max_length = 500
    if len(description) > max_length:
        return description[:max_length] + "..."

    return description


class GuardrailService:
    """Service class for guardrail operations."""

    def __init__(self, user_profile: UserProfile):
        self.user_profile = user_profile

    def validate_dish(self, dish: DishInfo, restaurant: RestaurantInfo) -> List[GuardrailResult]:
        """Validate a single dish against all guardrails."""
        return list(validate_dish_for_order(dish, restaurant, self.user_profile).values())

    def is_dish_safe(self, dish: DishInfo, restaurant: RestaurantInfo) -> bool:
        """Check if a dish passes all guardrails."""
        results = self.validate_dish(dish, restaurant)
        return all(r.is_valid for r in results)

    def get_violations(self, dish: DishInfo, restaurant: RestaurantInfo) -> List[str]:
        """Get list of violation reasons for a dish."""
        results = self.validate_dish(dish, restaurant)
        return [r.reason for r in results if not r.is_valid and r.reason]

    def validate_cart_total(self, total: float, force_confirm: bool = False) -> GuardrailResult:
        """Validate cart total against budget."""
        return validate_order_total(total, self.user_profile, force_confirm)