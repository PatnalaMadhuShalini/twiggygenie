"""Shared transactional commerce operations for REST, MCP and Genie."""
import hashlib, json, os
from datetime import timedelta
from fastapi import HTTPException
from sqlalchemy import select, delete
from .db import *
from . import policy

def one(db, model, external):
    row = db.scalar(select(model).where(model.external_id == external))
    if not row:
        raise HTTPException(404, "Record not found")
    return row
def prefs(db, user):
    p = db.scalar(select(Preference).where(Preference.user_id == user))
    if not p:
        raise HTTPException(404, "Profile not found")
    return p
def city(db, user):
    return db.scalar(select(Profile).where(Profile.user_id == user)).city
def cart(db, user, lock=False):
    q = select(Cart).where(Cart.user_id == user)
    c = db.scalar(q.with_for_update() if lock else q)
    if not c:
        c = Cart(user_id=user)
        db.add(c)
        db.flush()
    return c
def address(db, user):
    return db.scalar(select(Address).where(Address.user_id == user, Address.is_default.is_(True)))
def dish_data(d, r, addr=None):
    return dict(id=d.external_id, name=d.name, restaurant_id=r.external_id, restaurant=r.name,
                price=d.price, veg_type=d.veg_type, jain_friendly=d.jain_friendly,
                spice_level=d.spice_level, allergens=d.allergens, rating=d.rating,
                eta=policy.eta(d,r,addr), cuisine=r.cuisine, city=r.city)
def search(db, user, city_filter=None, cuisine=None, diet=None, allergens=None,
           max_price=None, min_rating=None, spice_level=None, max_eta=None, restaurant_id=None, query=None):
    p = prefs(db,user)
    addr = address(db,user)
    q = select(Dish,Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id).where(Restaurant.is_open.is_(True))
    q = q.where(Restaurant.city.ilike(city_filter or city(db,user)))
    if cuisine:
        q = q.where(Restaurant.cuisine.ilike("%"+cuisine+"%"))
    if restaurant_id:
        q = q.where(Restaurant.external_id == restaurant_id)
    if min_rating is not None:
        q = q.where(Dish.rating >= min_rating)
    if max_price is not None:
        q = q.where(Dish.price <= max_price)
    if spice_level is not None:
        q = q.where(Dish.spice_level == spice_level)
    extra = {policy.normalize(a) for a in (allergens or [])}
    out=[]
    for d,r in db.execute(q):
        if not policy.permitted(d,p) or (extra and (d.allergens is None or extra.intersection(map(policy.normalize,d.allergens)))):
            continue
        if diet and not policy.permitted(d, type("Diet",(),{"diet":diet,"allergens":[]})()):
            continue
        if query and query.lower() not in (d.name+" "+r.cuisine+" "+r.name).lower():
            continue
        entry=dish_data(d,r,addr)
        if max_eta is None or entry["eta"] <= max_eta:
            out.append(entry)
    return sorted(out,key=lambda x:(-x["rating"],x["price"],x["id"]))
def cart_view(db,user,c=None):
    c=c or cart(db,user)
    p=prefs(db,user)
    rows=db.execute(select(CartItem,Dish,Restaurant).join(Dish,CartItem.dish_id==Dish.id)
        .join(Restaurant,Dish.restaurant_id==Restaurant.id).where(CartItem.cart_id==c.id).order_by(Dish.external_id)).all()
    items=[]; subtotal=0; et=0
    for item,d,r in rows:
        info=dish_data(d,r,address(db,user))
        info["quantity"]=item.quantity
        items.append(info)
        subtotal+=round(d.price*item.quantity,2)
        et=max(et,info["eta"])
    fee=40 if items else 0
    tax=round(subtotal*0.05,2)
    return dict(id=c.id, version=c.version, items=items, subtotal=round(subtotal,2),
                delivery_fee=fee,taxes=tax,total=round(subtotal+fee+tax,2),eta=et)
def change_cart(db,user,dish_id,quantity,mode="add"):
    c=cart(db,user,True)
    d=one(db,Dish,dish_id)
    r=db.get(Restaurant,d.restaurant_id)
    if not (mode=="set" and quantity==0):
        policy.validate(d,r,prefs(db,user))
    existing=db.scalar(select(CartItem).where(CartItem.cart_id==c.id,CartItem.dish_id==d.id))
    previous=existing.quantity if existing else 0
    if mode=="add":
        if quantity < 1 or quantity > 20:
            raise HTTPException(422,"Quantity must be between 1 and 20")
        if any(x["restaurant_id"] != r.external_id for x in cart_view(db,user,c)["items"]):
            raise HTTPException(409,"Cart must contain items from one restaurant")
        if existing:
            existing.quantity+=quantity
            if existing.quantity>20:
                raise HTTPException(422,"Maximum quantity is 20")
        else:
            db.add(CartItem(cart_id=c.id,dish_id=d.id,quantity=quantity))
    elif mode=="set":
        if not existing:
            raise HTTPException(404,"Cart item not found")
        if quantity==0:
            db.delete(existing)
        elif 1<=quantity<=20:
            existing.quantity=quantity
        else:
            raise HTTPException(422,"Invalid quantity")
    c.version+=1
    db.flush()
    view=cart_view(db,user,c)
    if mode=="add" or quantity>previous:
        policy.budget(view["total"],prefs(db,user))
    return view
def snapshot(view):
    return hashlib.sha256(json.dumps(view,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def validate_cart(db,user,c):
    view=cart_view(db,user,c)
    if not view["items"]:
        raise HTTPException(422,"Cart is empty")
    p=prefs(db,user)
    for item in view["items"]:
        d=one(db,Dish,item["id"])
        policy.validate(d,db.get(Restaurant,d.restaurant_id),p)
    policy.budget(view["total"],p)
    return view
def preview(db,user):
    c=cart(db,user,True)
    view=validate_cart(db,user,c)
    import secrets
    conf=Confirmation(id=uid(),user_id=user,cart_id=c.id,
        snapshot=snapshot(view),expires_at=now()+timedelta(seconds=int(os.getenv("CONFIRM_TTL_SECONDS","300"))))
    db.add(conf)
    db.flush()
    return dict(confirmation_id=conf.id,expires_at=conf.expires_at.isoformat(),cart=view,
                requires_extra_confirmation=view["total"]>2000)
def place(db,user,confirmation_id,extra_confirmation=False):
    conf=db.scalar(select(Confirmation).where(Confirmation.id==confirmation_id,Confirmation.user_id==user).with_for_update())
    if not conf or conf.used or conf.expires_at <= now():
        raise HTTPException(409,"Confirmation is invalid, expired or already used")
    c=cart(db,user,True)
    view=validate_cart(db,user,c)
    if conf.cart_id != c.id or conf.snapshot != snapshot(view):
        raise HTTPException(409,"Cart changed. Preview again.")
    if view["total"]>2000 and not extra_confirmation:
        raise HTTPException(422,"Additional confirmation required for orders above ₹2,000")
    r=one(db,Restaurant,view["items"][0]["restaurant_id"])
    order=Order(user_id=user,restaurant_id=r.id,confirmation_id=conf.id,status="PLACED",total=view["total"],eta=view["eta"])
    db.add(order); db.flush()
    for item in view["items"]:
        d=one(db,Dish,item["id"])
        db.add(OrderItem(order_id=order.id,dish_id=d.id,name=d.name,quantity=item["quantity"],price=d.price))
    db.add(StatusEvent(order_id=order.id,status="PLACED"))
    conf.used=True
    db.execute(delete(CartItem).where(CartItem.cart_id==c.id))
    c.version+=1
    db.flush()
    return order_view(db,order)
def order_view(db,o):
    events=db.scalars(select(StatusEvent).where(StatusEvent.order_id==o.id).order_by(StatusEvent.created_at)).all()
    items=db.scalars(select(OrderItem).where(OrderItem.order_id==o.id)).all()
    return dict(id=o.id,status=o.status,total=o.total,eta=o.eta,created_at=o.created_at.isoformat(),
        items=[dict(name=i.name,quantity=i.quantity,price=i.price) for i in items],
        events=[dict(status=e.status,at=e.created_at.isoformat()) for e in events])
def get_order(db,user,order_id,lock=False):
    q=select(Order).where(Order.id==order_id,Order.user_id==user)
    o=db.scalar(q.with_for_update() if lock else q)
    if not o: raise HTTPException(404,"Order not found")
    return o
def cancel(db,user,order_id):
    o=get_order(db,user,order_id,True)
    if o.status not in ("PLACED","ACCEPTED"):
        raise HTTPException(409,"Order can no longer be cancelled")
    o.status="CANCELLED"
    db.add(StatusEvent(order_id=o.id,status=o.status))
    db.flush()
    return order_view(db,o)
STAGES=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
def advance():
    import time
    interval=float(os.getenv("SIMULATOR_STEP_SECONDS","15"))
    with Session.begin() as db:
        orders=db.scalars(select(Order).where(Order.status.in_(STAGES[:-1])).with_for_update()).all()
        for o in orders:
            latest=db.scalar(select(StatusEvent).where(StatusEvent.order_id==o.id).order_by(StatusEvent.created_at.desc()).limit(1))
            if latest and (now()-latest.created_at).total_seconds() >= interval:
                o.status=STAGES[STAGES.index(o.status)+1]
                db.add(StatusEvent(order_id=o.id,status=o.status))
