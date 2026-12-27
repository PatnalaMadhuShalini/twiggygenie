"""MCP Server for Twiggy Genie - Streamable HTTP transport."""
import os
import asyncio
import uuid
from datetime import datetime, timedelta
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from typing import List, Optional, Dict, Any

from backend.database.database import get_db, engine, Base, AsyncSessionLocal
from backend.models.user import User
from backend.models.restaurant import Restaurant
from backend.models.dish import Dish
from backend.models.order import Order, OrderItem, OrderStatus, OrderConfirmation, OrderStatusEvent
from backend.models.cart import Cart, CartItem
from backend.utils.auth import get_current_user, SECRET_KEY, ALGORITHM, create_access_token, decode_token, generate_confirmation_id
from backend.utils.guardrails import GuardrailService, DietType, UserProfile, GuardrailResult, DishInfo, RestaurantInfo, check_budget
from pydantic import BaseModel, Field

security = HTTPBearer()

# Create tables
Base.metadata.create_all(bind=engine)

# FastAPI app
app = FastAPI(
    title="Twiggy Genie MCP Server",
    description="MCP server for Twiggy Genie AI food ordering platform",
    version="1.0.0"
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Bearer token dependency
async def get_user_from_token(
    credentials: HTTPAuthorizationCredentials = Depends(security)
) -> Dict[str, Any]:
    """Get authenticated user from Bearer token."""
    token = credentials.credentials
    payload = decode_token(token)
    # In production, verify against user DB
    # For now, return payload
    return payload

# ---- Pydantic Schemas ----

class RestaurantSearch(BaseModel):
    city: Optional[str] = None
    cuisine: Optional[str] = None
    diet: Optional[str] = None  # veg, nonveg, jain, eggetarian
    allergens: Optional[List[str]] = None
    max_price: Optional[float] = None
    min_rating: Optional[float] = None
    max_eta: Optional[int] = None
    is_jain_friendly: Optional[bool] = None

class DishSearch(BaseModel):
    restaurant_id: Optional[str] = None
    cuisine: Optional[str] = None
    diet: Optional[str] = None
    max_price: Optional[float] = None
    min_rating: Optional[float] = None
    spice_level: Optional[str] = None
    allergens: Optional[List[str]] = None

class CartItemCreate(BaseModel):
    dish_id: str = Field(..., description="Dish external ID")
    quantity: int = Field(default=1, ge=1)
    special_instructions: Optional[str] = None

class OrderPreviewRequest(BaseModel):
    user_id: str = Field(..., description="Authenticated user ID")
    restaurant_id: str = Field(..., description="Restaurant external ID")

# ---- MCP Tools ----

@app.post("/api/mcp/search_restaurants")
async def search_restaurants(
    search_params: RestaurantSearch,
    user: Dict = Depends(get_user_from_token)
):
    """Search restaurants with filters."""
    from sqlalchemy import select
    from backend.models.restaurant import Restaurant

    async with AsyncSessionLocal() as session:
        query = select(Restaurant)

        if search_params.city:
            query = query.where(Restaurant.city.ilike(f"%{search_params.city}%"))
        if search_params.cuisine:
            query = query.where(Restaurant.cuisines.contains([search_params.cuisine]))
        if search_params.diet:
            # Filter based on diet compatibility - simplified
            pass
        if search_params.max_price:
            query = query.where(Restaurant.delivery_fee <= search_params.max_price)
        if search_params.min_rating:
            query = query.where(Restaurant.rating >= search_params.min_rating)
        if search_params.max_eta:
            query = query.where(Restaurant.estimated_delivery_time <= search_params.max_eta)
        if search_params.is_jain_friendly:
            query = query.where(Restaurant.is_jain_friendly.is_(True))

        result = await session.execute(query.offset(0).limit(50))
        restaurants = result.scalars().all()

        return {
            "success": True,
            "restaurants": [
                {
                    "id": str(r.id),
                    "name": r.name,
                    "city": r.city,
                    "cuisines": r.cuisines or [],
                    "rating": r.rating,
                    "is_open": r.is_open,
                    "estimated_delivery_time": r.estimated_delivery_time
                }
                for r in restaurants
            ]
        }

class MenuRequest(BaseModel):
    restaurant_id: str = Field(..., description="Restaurant external ID or internal ID")

@app.post("/api/mcp/get_menu")
async def get_menu(
    request: MenuRequest,
    user: Dict = Depends(get_user_from_token)
):
    """Get menu items from a restaurant."""
    from sqlalchemy import select
    from backend.models.dish import Dish
    from backend.models.restaurant import Restaurant

    async with AsyncSessionLocal() as session:
        # Get restaurant - try both external_id and id
        result = await session.execute(
            select(Restaurant).where(
                (Restaurant.external_id == request.restaurant_id) | (Restaurant.id == uuid.UUID(request.restaurant_id))
            )
        )
        restaurant = result.scalar_one_or_none()

        if not restaurant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Restaurant not found"
            )

        # Get dishes
        query = select(Dish).where(Dish.restaurant_id == restaurant.id, Dish.is_available == True)
        result = await session.execute(query)
        dishes = result.scalars().all()

        return {
            "success": True,
            "restaurant": {
                "id": str(restaurant.id),
                "name": restaurant.name,
                "city": restaurant.city
            },
            "dishes": [
                {
                    "id": str(d.id),
                    "external_id": d.external_id,
                    "name": d.name,
                    "description": d.description or "",
                    "price": d.price,
                    "cuisine": d.cuisine or "",
                    "diet_type": d.diet_type,
                    "is_jain_friendly": d.is_jain_friendly,
                    "spice_level": d.spice_level,
                    "allergens": d.allergens or [],
                    "preparation_time": d.preparation_time,
                    "rating": d.rating
                }
                for d in dishes
            ]
        }

@app.post("/api/mcp/add_to_cart")
async def add_to_cart(
    item: CartItemCreate,
    user: Dict = Depends(get_user_from_token)
):
    """Add item to cart with validation."""
    from sqlalchemy import select
    from backend.models.dish import Dish
    from backend.models.cart import Cart, CartItem
    from backend.utils.guardrails import GuardrailService, DishInfo, RestaurantInfo

    async with AsyncSessionLocal() as session:
        # Get dish - try both external_id and id
        result = await session.execute(
            select(Dish).where(
                (Dish.external_id == item.dish_id) | (Dish.id == uuid.UUID(item.dish_id))
            )
        )
        dish = result.scalar_one_or_none()

        if not dish:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Dish not found"
            )

        # Get or create user's cart
        result = await session.execute(select(Cart).where(Cart.user_id == uuid.UUID(user["id"])))
        cart = result.scalar_one_or_none()

        if not cart:
            cart = Cart(user_id=uuid.UUID(user["id"]))
            session.add(cart)
            await session.flush()

        # Validate dish against guardrails
        # We need restaurant info - get it
        result = await session.execute(select(Restaurant).where(Restaurant.id == dish.restaurant_id))
        restaurant = result.scalar_one_or_none()

        user_profile_data = user.get("profile", {})
        user_profile = UserProfile(
            diet=user_profile_data.get("diet", "nonveg"),
            allergens=user_profile_data.get("allergens", []),
            city=user_profile_data.get("city", "Bengaluru"),
            budget=user_profile_data.get("budget", 500.0)
        )

        guardrail_service = GuardrailService(user_profile)

        # Check if restaurant is open
        restaurant_info = RestaurantInfo(
            id=str(restaurant.id),
            name=restaurant.name,
            is_open=restaurant.is_open,
            city=restaurant.city,
            cuisines=restaurant.cuisines or []
        )

        dish_info = DishInfo(
            id=str(dish.id),
            name=dish.name,
            diet_type=dish.diet_type,
            is_jain_friendly=dish.is_jain_friendly,
            allergens=dish.allergens or [],
            price=dish.price
        )

        # Run all validations
        results = guardrail_service.validate_dish(dish_info, restaurant_info)

        violations = [r.reason for r in results if not r.is_valid and r.reason]
        if violations:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Dish validation failed: {', '.join(violations)}"
            )

        # Check if adding would exceed budget
        cart_result = cart.calculate_totals()
        new_total = cart_result["subtotal"] + (item.quantity * dish.price)
        budget_check = check_budget(new_total, user_profile)

        if not budget_check.is_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=budget_check.reason
            )

        # Check for duplicate (same dish already in cart)
        existing_item = await session.execute(
            select(CartItem).where(
                CartItem.cart_id == cart.id,
                CartItem.dish_id == dish.id
            )
        )
        existing = existing_item.scalar_one_or_none()

        if existing:
            existing.quantity += item.quantity
        else:
            cart_item = CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=item.quantity,
                price_at_add=dish.price
            )
            session.add(cart_item)

        await session.commit()
        await session.refresh(cart)

        # Recalculate totals
        cart.calculate_totals()

        return {
            "success": True,
            "cart_id": str(cart.id),
            "message": f"Added {item.quantity}x {dish.name} to cart",
            "cart": {
                "items": [
                    {
                        "id": str(ci.id),
                        "dish_id": str(ci.dish_id),
                        "name": dish.name
                    }
                    for ci in cart.items
                ],
                "subtotal": cart.subtotal_amount,
                "total": cart.total_amount
            }
        }

@app.post("/api/mcp/view_cart")
async def view_cart(
    user: Dict = Depends(get_user_from_token)
):
    """View authenticated user's cart."""
    from sqlalchemy import select
    from backend.models.cart import Cart
    from backend.models.dish import Dish

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Cart).where(Cart.user_id == uuid.UUID(user["id"])))
        cart = result.scalar_one_or_none()

        if not cart:
            return {
                "success": True,
                "cart": {
                    "items": [],
                    "subtotal": 0.0,
                    "delivery_fee": 40.0,
                    "taxes": 0.0,
                    "total": 40.0,
                    "estimated_delivery_time": 30
                }
            }

        # Get dish details
        dish_ids = [item.dish_id for item in cart.items]
        dish_lookup = {}
        if dish_ids:
            placeholders = ", ".join(["$" + str(i) for i in range(len(dish_ids))])
            result = await session.execute(
                select(Dish).where(Dish.id.in_(dish_ids))
            )
            for d in result.scalars().all():
                dish_lookup[str(d.id)] = d

        items_detail = []
        for item in cart.items:
            dish = dish_lookup.get(str(item.dish_id))
            if dish:
                items_detail.append({
                    "id": str(item.id),
                    "dish_id": str(item.dish_id),
                    "name": dish.name,
                    "price": item.price_at_add,
                    "quantity": item.quantity,
                    "special_instructions": item.special_instructions or "",
                    "image_url": dish.image_url or ""
                })

        totals = cart.calculate_totals()

        return {
            "success": True,
            "cart": {
                "items": items_detail,
                "subtotal": totals["subtotal"],
                "delivery_fee": cart.delivery_fee,
                "taxes": totals["taxes"],
                "total": totals["total"],
                "estimated_delivery_time": cart.estimated_delivery_time
            }
        }

@app.post("/api/mcp/preview_order")
async def preview_order(
    request: OrderPreviewRequest,
    user: Dict = Depends(get_user_from_token)
):
    """Generate order preview with confirmation ID."""
    from sqlalchemy import select
    from backend.models.cart import Cart
    from backend.models.restaurant import Restaurant
    from backend.models.order import OrderConfirmation
    import uuid as uuid_mod

    async with AsyncSessionLocal() as session:
        # Get cart
        result = await session.execute(select(Cart).where(Cart.user_id == uuid.UUID(user["id"])))
        cart = result.scalar_one_or_none()

        if not cart or not cart.items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cart is empty"
            )

        # Get restaurant
        result = await session.execute(select(Restaurant).where(Restaurant.id == uuid.UUID(request.restaurant_id)))
        restaurant = result.scalar_one_or_none()

        if not restaurant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Restaurant not found"
            )

        # Calculate totals
        cart.calculate_totals()

        # Build dish lookup for preview items
        dish_ids = [item.dish_id for item in cart.items]
        dish_lookup = {}
        if dish_ids:
            from sqlalchemy import select as sa_select
            from backend.models.dish import Dish
            result = await session.execute(
                sa_select(Dish).where(Dish.id.in_(dish_ids))
            )
            for d in result.scalars().all():
                dish_lookup[str(d.id)] = d

        # Generate confirmation ID
        confirmation_id = generate_confirmation_id()

        # Create expiration (15 minutes from now)
        from datetime import datetime, timedelta
        expires_at = datetime.utcnow() + timedelta(minutes=15)

        # Create confirmation record
        confirmation = OrderConfirmation(
            user_id=uuid.UUID(user["id"]),
            confirmation_id=confirmation_id,
            cart_snapshot=[{
                "dish_id": str(item.dish_id),
                "quantity": item.quantity,
                "price_at_add": item.price_at_add
            } for item in cart.items],
            total_amount=cart.total_amount,
            restaurant_id=request.restaurant_id,
            expires_at=expires_at
        )

        session.add(confirmation)
        await session.commit()

        return {
            "success": True,
            "confirmation_id": confirmation_id,
            "order_preview": {
                "restaurant_name": restaurant.name,
                "items": [
                    {
                        "name": dish_lookup.get(str(item.dish_id), {}).get("name", "Unknown"),
                        "quantity": item.quantity,
                        "price": item.price_at_add,
                        "dish_external_id": str(item.dish_id)
                    }
                    for item in cart.items
                ],
                "subtotal": cart.subtotal_amount,
                "delivery_fee": cart.delivery_fee,
                "taxes": cart.taxes,
                "total": cart.total_amount,
                "estimated_delivery_time": cart.estimated_delivery_time,
                "confirmation_id": confirmation_id,
                "expires_in_minutes": 15
            }
        }

@app.post("/api/mcp/place_order")
async def place_order(
    confirmation_id: str = Field(..., description="Valid confirmation ID"),
    user: Dict = Depends(get_user_from_token)
):
    """Place order with confirmation ID validation."""
    from sqlalchemy import select
    from backend.models.order import Order, OrderStatus, OrderConfirmation
    from backend.models.cart import Cart
    from backend.models.user import User
    from datetime import datetime

    async with AsyncSessionLocal() as session:
        # Find confirmation
        result = await session.execute(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_id == confirmation_id
            )
        )
        confirmation = result.scalar_one_or_none()

        if not confirmation:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid confirmation ID"
            )

        # Check if expired
        if confirmation.is_expired():
            # Mark as expired
            confirmation.is_valid = False
            await session.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Confirmation has expired"
            )

        # Check if already used
        if not confirmation.is_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Confirmation has already been used"
            )

        # Check cart hasn't changed - simplified check
        # In production, compare full cart snapshot

        # Get user profile
        user_profile_data = user.get("profile", {})
        from backend.utils.guardrails import UserProfile, GuardrailService, DishInfo, RestaurantInfo

        user_profile = UserProfile(
            diet=user_profile_data.get("diet", "nonveg"),
            allergens=user_profile_data.get("allergens", []),
            city=user_profile_data.get("city", "Bengaluru"),
            budget=user_profile_data.get("budget", 500.0)
        )

        # Get cart
        result = await session.execute(select(Cart).where(Cart.user_id == uuid.UUID(user["id"])))
        cart = result.scalar_one_or_none()

        if not cart or not cart.items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cart is empty"
            )

        # Get restaurant
        result = await session.execute(select(Restaurant).where(Restaurant.id == confirmation.restaurant_id))
        restaurant = result.scalar_one_or_none()

        if not restaurant or not restaurant.is_open:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Restaurant is closed"
            )

        # Validate all items against guardrails
        for item in cart.items:
            result = await session.execute(select(Dish).where(Dish.id == item.dish_id))
            dish = result.scalar_one_or_none()

            if not dish:
                continue

            restaurant_info = RestaurantInfo(
                id=str(restaurant.id),
                name=restaurant.name,
                is_open=restaurant.is_open,
                city=restaurant.city,
                cuisines=restaurant.cuisines or []
            )

            dish_info = DishInfo(
                id=str(dish.id),
                name=dish.name,
                diet_type=dish.diet_type,
                is_jain_friendly=dish.is_jain_friendly,
                allergens=dish.allergens or [],
                price=dish.price
            )

            results = GuardrailService(user_profile).validate_dish(dish_info, restaurant_info)

            violations = [r.reason for r in results if not r.is_valid and r.reason]
            if violations:
                # Mark confirmation as invalid
                confirmation.is_valid = False
                await session.commit()
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Diet/allergen violation: {violations[0]}"
                )

        # Validate budget
        cart.calculate_totals()
        budget_check = GuardrailService(user_profile).validate_order_total(cart.total_amount)

        if not budget_check.is_valid:
            # Mark confirmation as invalid
            confirmation.is_valid = False
            await session.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=budget_check.reason
            )

        # Use atomic transaction to consume confirmation and create order
        try:
            # Create order
            order_number = f"ORD-{uuid_mod.uuid4().hex[:8].upper()}"
            order = Order(
                user_id=uuid.UUID(user["id"]),
                restaurant_id=confirmation.restaurant_id,
                order_number=order_number,
                status=OrderStatus.PLACED,
                subtotal_amount=cart.subtotal_amount,
                delivery_fee=cart.delivery_fee,
                taxes=cart.taxes,
                total_amount=cart.total_amount,
                delivery_address_id=None,  # Would get from user profile
                confirmation_id_used=confirmation_id,
                placed_at=datetime.utcnow()
            )

            session.add(order)
            await session.flush()

            # Create order items
            for item in cart.items:
                result = await session.execute(select(Dish).where(Dish.id == item.dish_id))
                dish = result.scalar_one_or_none()

                if dish:
                    order_item = OrderItem(
                        order_id=order.id,
                        dish_id=dish.id,
                        quantity=item.quantity,
                        price_at_order=dish.price
                    )
                    session.add(order_item)

                    # Update dish availability if needed
                    dish.is_available = False  # or manage availability differently

            # Mark confirmation as used
            confirmation.mark_used()

            # Create status event
            status_event = OrderStatusEvent(
                order_id=order.id,
                status=OrderStatus.PLACED,
                notes="Order placed successfully"
            )
            session.add(status_event)

            # Clear cart
            # In a real app, we might keep the cart for history, or clear it

            await session.commit()

            return {
                "success": True,
                "order_id": str(order.id),
                "order_number": order_number,
                "status": order.status,
                "total_amount": order.total_amount,
                "confirmation_id": confirmation_id,
                "message": "Order placed successfully"
            }

        except Exception as e:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to place order: {str(e)}"
            )

@app.post("/api/mcp/track_order")
async def track_order(
    order_id: str,
    user: Dict = Depends(get_user_from_token)
):
    """Track order status."""
    from sqlalchemy import select
    from backend.models.order import Order

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Order).where(Order.id == uuid.UUID(order_id)))
        order = result.scalar_one_or_none()

        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found"
            )

        # Check ownership
        if str(order.user_id) != user["id"] and user.get("role") != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied - not your order"
            )

        # Get status events
        result = await session.execute(
            select(OrderStatusEvent).where(OrderStatusEvent.order_id == order.id).order_by(OrderStatusEvent.timestamp)
        )
        events = result.scalars().all()

        return {
            "success": True,
            "order_id": str(order.id),
            "order_number": order.order_number,
            "status": order.status,
            "status_history": [
                {
                    "status": event.status,
                    "timestamp": event.timestamp.isoformat() if event.timestamp else None,
                    "notes": event.notes
                }
                for event in events
            ],
            "estimated_delivery": order.estimated_delivery_time,
            "actual_delivery": order.actual_delivery_time
        }

@app.post("/api/mcp/cancel_order")
async def cancel_order(
    order_id: str,
    user: Dict = Depends(get_user_from_token)
):
    """Cancel an order."""
    from sqlalchemy import select, update
    from backend.models.order import Order, OrderStatus
    from backend.models.cart import Cart

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Order).where(Order.id == uuid.UUID(order_id)))
        order = result.scalar_one_or_none()

        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found"
            )

        # Check ownership
        if str(order.user_id) != user["id"] and user.get("role") != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied - not your order"
            )

        # Check lifecycle rules
        if order.status in [OrderStatus.DELIVERED, OrderStatus.CANCELLED]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot cancel order in '{order.status}' status"
            )

        # Check if restaurant is closed (simplified)
        # if not restaurant.is_open: ...

        # Cancel order
        order.status = OrderStatus.CANCELLED
        order.cancelled_at = datetime.utcnow()
        order.cancelled_reason = "Customer cancelled"

        # Create status event
        status_event = OrderStatusEvent(
            order_id=order.id,
            status=OrderStatus.CANCELLED,
            notes="Order cancelled by customer"
        )
        session.add(status_event)

        # Return items to cart or refund
        # ...

        await session.commit()

        return {
            "success": True,
            "order_id": str(order.id),
            "order_number": order.order_number,
            "status": order.status,
            "message": "Order cancelled successfully"
        }

@app.post("/api/eval/token")
async def get_eval_token(
    user_id: str = Field(..., description="User ID for the test user"),
    db: Session = Depends(get_db)
):
    """Create a fresh test user with persisted profile and return valid bearer token for evaluation."""
    from backend.models.user import UserProfile

    # Create a fresh test user
    test_user = User(
        email=f"test_{user_id}@example.com",
        full_name=f"Test User {user_id}"
    )
    db.add(test_user)
    db.flush()

    # Create persisted profile
    test_profile = UserProfile(
        user_id=test_user.id,
        diet="nonveg",
        allergens=[],
        city="Bengaluru",
        budget=500.0
    )
    db.add(test_profile)

    # Set up JWT token
    access_token = create_access_token(
        data={"sub": str(test_user.id), "role": "user"}
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user_id": str(test_user.id),
        "email": test_user.email,
        "full_name": test_user.full_name
    }