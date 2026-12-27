"""FastAPI and authenticated Streamable HTTP MCP entry point."""
import asyncio, contextvars, os
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, EmailStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from .db import *
from .security import token, identify, hasher, verify_password, secret
from . import commerce as c
from .policy import normalize

hostnames=[h.strip() for h in os.getenv("MCP_ALLOWED_HOSTS","").split(",") if h.strip()]
if os.getenv("RENDER_EXTERNAL_HOSTNAME"): hostnames.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])
allowed_hosts=["127.0.0.1","127.0.0.1:*","localhost","localhost:*","[::1]","[::1]:*"]+hostnames
allowed_origins=["http://127.0.0.1:*","http://localhost:*","http://[::1]:*"]+[o.strip() for o in os.getenv("MCP_ALLOWED_ORIGINS","").split(",") if o.strip()]
mcp=FastMCP("Twiggy Genie",streamable_http_path="/mcp",stateless_http=True,json_response=True,transport_security=TransportSecuritySettings(allowed_hosts=allowed_hosts,allowed_origins=allowed_origins))
mcp_user=contextvars.ContextVar("mcp_user")
mcp_db=contextvars.ContextVar("mcp_db",default=None)
bearer=HTTPBearer(auto_error=False)
def current(auth: HTTPAuthorizationCredentials=Depends(bearer)):
    if not auth or auth.scheme.lower()!="bearer": raise HTTPException(401,"Bearer token required")
    return identify(auth.credentials)
class MCPAuth:
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["path"].rstrip("/")!="/mcp":
            return await self.app(scope,receive,send)
        headers=dict(scope["headers"])
        auth=headers.get(b"authorization",b"").decode("latin1")
        try:
            if not auth.lower().startswith("bearer "): raise HTTPException(401,"Bearer token required")
            user=await asyncio.to_thread(identify,auth[7:])
        except HTTPException as e:
            return await JSONResponse({"detail":e.detail},status_code=401,headers={"WWW-Authenticate":"Bearer"})(scope,receive,send)
        handle=mcp_user.set(user)
        try: await self.app(scope,receive,send)
        finally: mcp_user.reset(handle)

def run_op(fn,*args):
    db=mcp_db.get()
    if db is not None: return fn(db,mcp_user.get(),*args)
    with Session.begin() as db: return fn(db,mcp_user.get(),*args)
class DishOut(BaseModel):
    id: str
    name: str
    restaurant_id: str
    restaurant: str
    price: float
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    rating: float
    eta: int
    cuisine: str
    city: str

class CartItemOut(DishOut):
    quantity: int

class RestaurantOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    sample_dish: DishOut

class SearchOut(BaseModel):
    restaurants: list[RestaurantOut]

class MenuOut(BaseModel):
    dishes: list[DishOut]

class CartOut(BaseModel):
    id: str
    version: int
    items: list[CartItemOut]
    subtotal: float
    delivery_fee: float
    taxes: float
    total: float
    eta: int

class PreviewOut(BaseModel):
    confirmation_id: str
    expires_at: str
    cart: CartOut
    requires_extra_confirmation: bool

class OrderItemOut(BaseModel):
    name: str
    quantity: int
    price: float

class EventOut(BaseModel):
    status: str
    at: str

class OrderOut(BaseModel):
    id: str
    status: str
    total: float
    eta: int
    created_at: str
    items: list[OrderItemOut]
    events: list[EventOut]

@mcp.tool()
def search_restaurants(city: str|None=None,cuisine: str|None=None,diet: str|None=None,
    allergens: list[str]|None=None,max_price: float|None=None,min_rating: float|None=None,
    spice_level: int|None=None,max_eta: int|None=None) -> SearchOut:
    """Find open restaurants with eligible dishes. Prices are per dish, ETA is estimated."""
    def search(db,u):
        dishes=c.search(db,u,city,cuisine,diet,allergens,max_price,min_rating,spice_level,max_eta)
        groups={}
        for d in dishes:
            groups.setdefault(d["restaurant_id"],{"id":d["restaurant_id"],"name":d["restaurant"],"city":d["city"],"cuisine":d["cuisine"],"sample_dish":d})
        return {"restaurants":list(groups.values())[:50]}
    return run_op(search)
@mcp.tool()
def get_menu(restaurant_id: str) -> MenuOut:
    """Get the authenticated user's eligible menu items for a restaurant."""
    def menu(db,u):
        c.one(db,Restaurant,restaurant_id)
        return {"dishes":c.search(db,u,restaurant_id=restaurant_id)}
    return run_op(menu)
@mcp.tool()
def add_to_cart(dish_id: str,quantity: int=1) -> CartOut:
    """Add an eligible dish to the user's cart. Enforces budget and one restaurant."""
    return run_op(c.change_cart,dish_id,quantity)
@mcp.tool()
def view_cart() -> CartOut:
    """View the current user's cart and server-calculated totals."""
    return run_op(c.cart_view)
@mcp.tool()
def preview_order() -> PreviewOut:
    """Prepare a short-lived, single-use confirmation for the current cart. Does not order."""
    return run_op(c.preview)
@mcp.tool()
def place_order(confirmation_id: str,extra_confirmation: bool=False) -> OrderOut:
    """Place only after the user explicitly approves the exact preview. Extra approval required above ₹2,000."""
    return run_op(c.place,confirmation_id,extra_confirmation)
@mcp.tool()
def track_order(order_id: str) -> OrderOut:
    """Retrieve the user's order and persisted status timeline."""
    return run_op(lambda db,u:c.order_view(db,c.get_order(db,u,order_id)))
@mcp.tool()
def cancel_order(order_id: str) -> OrderOut:
    """Cancel the user's order before preparation begins."""
    return run_op(c.cancel,order_id)

async def simulator():
    while True:
        try: await asyncio.to_thread(c.advance)
        except Exception as exc:
            import logging
            logging.getLogger(__name__).exception("Simulator failed: %s",exc)
        await asyncio.sleep(2)
@asynccontextmanager
async def lifespan(app):
    secret()
    if os.getenv("AUTO_SEED","true").lower()=="true":
        from .seed import seed
        await asyncio.to_thread(seed)
    async with mcp.session_manager.run():
        task=asyncio.create_task(simulator())
        try: yield
        finally:
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass
app=FastAPI(title="Twiggy Genie",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=os.getenv("CORS_ORIGINS","http://localhost:3000").split(","),
    allow_credentials=False,allow_methods=["*"],allow_headers=["Authorization","Content-Type","Mcp-Session-Id"],
    expose_headers=["Mcp-Session-Id"])
class ProfileIn(BaseModel):
    diet: Literal["veg","nonveg","jain","eggetarian"]="veg"
    allergens: list[str]=Field(default_factory=list,max_length=30)
    city: str=Field(default="Bengaluru",min_length=1,max_length=80)
    budget: float=Field(default=500,gt=0,le=100000)
class Signup(ProfileIn):
    email: str=Field(min_length=3,max_length=254)
    password: str=Field(min_length=8,max_length=128)
class Login(BaseModel):
    email: str
    password: str=Field(max_length=128)
class AddressIn(BaseModel):
    label: str=Field(default="Home",max_length=80)
    address: str=Field(min_length=1,max_length=500)
    city: str=Field(min_length=1,max_length=80)
    latitude: float|None=Field(default=None,ge=-90,le=90)
    longitude: float|None=Field(default=None,ge=-180,le=180)
class ItemIn(BaseModel):
    dish_id: str
    quantity: int=Field(ge=1,le=20)
class Quantity(BaseModel):
    quantity: int=Field(ge=0,le=20)
class Place(BaseModel):
    confirmation_id: str=Field(min_length=1,max_length=100)
    extra_confirmation: bool=False

def create_user(db,email,password,p):
    u=User(email=email.strip().lower(),password_hash=hasher.hash(password))
    db.add(u); db.flush()
    db.add(Profile(user_id=u.id,city=p.city))
    db.add(Preference(user_id=u.id,diet=p.diet,allergens=[normalize(x) for x in p.allergens],budget=p.budget))
    db.add(Cart(user_id=u.id))
    db.flush()
    return {"token":token(u.id)}
@app.get("/health")
def health(): return {"status":"ok"}
@app.post("/api/auth/signup")
def signup(p: Signup):
    if "@" not in p.email: raise HTTPException(422,"Valid email required")
    try:
        with Session.begin() as db: return create_user(db,p.email,p.password,p)
    except IntegrityError: raise HTTPException(409,"Email already registered")
@app.post("/api/auth/login")
def login(p: Login):
    with Session() as db:
        u=db.scalar(select(User).where(User.email==p.email.strip().lower()))
        if not u or not verify_password(u.password_hash,p.password): raise HTTPException(401,"Invalid credentials")
        return {"token":token(u.id)}
@app.post("/api/auth/logout")
def logout(user=Depends(current)): return {"ok":True}
@app.post("/api/eval/token")
def eval_token(p: ProfileIn):
    import secrets
    if os.getenv("ENABLE_EVAL_TOKEN","false").lower()!="true":
        raise HTTPException(403,"Evaluation token endpoint is disabled")
    with Session.begin() as db: return create_user(db,secrets.token_hex(16)+"@eval.invalid",secrets.token_urlsafe(32),p)
@app.get("/api/profile")
def profile(user=Depends(current)):
    with Session() as db:
        p=c.prefs(db,user); a=c.address(db,user)
        return dict(diet=p.diet,allergens=p.allergens,budget=p.budget,city=c.city(db,user),
            address=address_data(a) if a else None)
@app.put("/api/profile")
def update_profile(p: ProfileIn,user=Depends(current)):
    with Session.begin() as db:
        pref=c.prefs(db,user); pref.diet=p.diet; pref.allergens=[normalize(x) for x in p.allergens]; pref.budget=p.budget
        db.scalar(select(Profile).where(Profile.user_id==user)).city=p.city
    return profile(user)
def address_data(a):
    return dict(id=a.id,label=a.label,address=a.address,city=a.city,latitude=a.latitude,longitude=a.longitude)
@app.get("/api/addresses")
def addresses(user=Depends(current)):
    with Session() as db: return [address_data(a) for a in db.scalars(select(Address).where(Address.user_id==user))]
@app.post("/api/addresses")
def add_address(p: AddressIn,user=Depends(current)):
    with Session.begin() as db:
        from sqlalchemy import update
        db.execute(update(Address).where(Address.user_id==user).values(is_default=False))
        a=Address(user_id=user,is_default=True,**p.model_dump()); db.add(a); db.flush()
        return address_data(a)
@app.delete("/api/addresses/{address_id}")
def delete_address(address_id: str,user=Depends(current)):
    with Session.begin() as db:
        a=db.scalar(select(Address).where(Address.id==address_id,Address.user_id==user))
        if not a: raise HTTPException(404,"Address not found")
        db.delete(a)
    return {"ok":True}
@app.get("/api/restaurants")
def restaurants(city: str|None=None,cuisine: str|None=None,user=Depends(current)):
    with Session() as db:
        ds=c.search(db,user,city_filter=city,cuisine=cuisine)
        return {"restaurants":list({d["restaurant_id"]:dict(id=d["restaurant_id"],name=d["restaurant"],city=d["city"],cuisine=d["cuisine"]) for d in ds}.values())}
@app.get("/api/restaurants/{restaurant_id}")
def restaurant(restaurant_id: str,user=Depends(current)):
    with Session() as db:
        r=c.one(db,Restaurant,restaurant_id)
        return dict(id=r.external_id,name=r.name,city=r.city,cuisine=r.cuisine,rating=r.rating,is_open=r.is_open,description=r.description)
@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str,user=Depends(current)):
    with Session() as db:
        c.one(db,Restaurant,restaurant_id)
        return {"dishes":c.search(db,user,restaurant_id=restaurant_id)}
@app.get("/api/dishes/search")
def dishes(city: str|None=None,cuisine: str|None=None,diet: str|None=None,
    allergens: list[str]=Query(default=[]),max_price: float|None=None,min_rating: float|None=None,
    spice_level: int|None=None,max_eta: int|None=None,query: str|None=None,user=Depends(current)):
    with Session() as db:
        return {"dishes":c.search(db,user,city,cuisine,diet,allergens,max_price,min_rating,spice_level,max_eta,query=query)[:100]}
@app.get("/api/cart")
def get_cart(user=Depends(current)):
    with Session.begin() as db: return c.cart_view(db,user)
@app.post("/api/cart/items")
def add_item(p: ItemIn,user=Depends(current)):
    with Session.begin() as db: return c.change_cart(db,user,p.dish_id,p.quantity)
@app.put("/api/cart/items/{dish_id}")
def set_item(dish_id: str,p: Quantity,user=Depends(current)):
    with Session.begin() as db: return c.change_cart(db,user,dish_id,p.quantity,"set")
@app.post("/api/orders/preview")
def preview(user=Depends(current)):
    with Session.begin() as db: return c.preview(db,user)
@app.post("/api/orders")
def place(p: Place,user=Depends(current)):
    with Session.begin() as db: return c.place(db,user,p.confirmation_id,p.extra_confirmation)
@app.get("/api/orders")
def orders(user=Depends(current)):
    with Session() as db:
        return [c.order_view(db,o) for o in db.scalars(select(Order).where(Order.user_id==user).order_by(Order.created_at.desc()))]
@app.get("/api/orders/{order_id}")
def order(order_id: str,user=Depends(current)):
    with Session() as db: return c.order_view(db,c.get_order(db,user,order_id))
@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str,user=Depends(current)):
    with Session.begin() as db: return c.cancel(db,user,order_id)

from .agent import router as agent_router, install
install(current)
app.include_router(agent_router)
@app.get("/api/discover")
def discover():
    with Session() as db:
        rows=db.scalars(select(Restaurant).where(Restaurant.is_open.is_(True)).order_by(Restaurant.rating.desc()).limit(12))
        return {"restaurants":[dict(id=r.external_id,name=r.name,city=r.city,cuisine=r.cuisine,rating=r.rating) for r in rows]}

app.mount("/",MCPAuth(mcp.streamable_http_app()))
