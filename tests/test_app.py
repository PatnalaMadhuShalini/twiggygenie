import os, tempfile
from pathlib import Path
os.environ["DATABASE_URL"]="sqlite:///"+str(Path(tempfile.mkdtemp())/"test.db").replace("\\","/")
os.environ["JWT_SECRET"]="test-only-"+("a"*48)
os.environ["ENABLE_EVAL_TOKEN"]="true"
os.environ["SIMULATOR_STEP_SECONDS"]="0"
import pytest
from fastapi.testclient import TestClient
from backend.main import app
from backend.db import Session, Dish, Restaurant
from sqlalchemy import select
from backend import policy, commerce

@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://localhost:8000") as c: yield c
def user(client,**kw):
    r=client.post("/api/eval/token",json={"diet":"veg","city":"Bengaluru","allergens":["peanut"],"budget":1000,**kw})
    assert r.status_code==200
    return {"Authorization":"Bearer "+r.json()["token"]}
def rpc(client,h,name,args=None):
    return client.post("/mcp",headers={**h,"Accept":"application/json, text/event-stream"},
        json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":args or {}}})
def safe_dish():
    with Session() as db:
        p=type("P",(),{"diet":"veg","allergens":["peanut"]})()
        for d,r in db.execute(select(Dish,Restaurant).join(Restaurant,Dish.restaurant_id==Restaurant.id)):
            if r.is_open and r.city=="Bengaluru" and d.price*1.05+40<=1000 and policy.permitted(d,p):
                return d.external_id,r.external_id
    raise AssertionError("No eligible dataset dish")
def test_auth(client):
    assert client.post("/api/auth/signup",json={"email":"test@example.com","password":"secure-password"}).status_code==200
    assert client.post("/api/auth/login",json={"email":"test@example.com","password":"secure-password"}).status_code==200
    assert client.get("/api/profile",headers={"Authorization":"Bearer invalid"}).status_code==401
    assert client.get("/api/profile").status_code==401
def test_dataset(client):
    from sqlalchemy import func
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(Restaurant))==120
        assert db.scalar(select(func.count()).select_from(Dish))==3000
def test_mcp_auth_and_tools(client):
    assert rpc(client,{},"view_cart").status_code==401
    h=user(client)
    r=client.post("/mcp",headers={**h,"Accept":"application/json, text/event-stream"},
        json={"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}})
    assert {t["name"] for t in r.json()["result"]["tools"]}=={
        "search_restaurants","get_menu","add_to_cart","view_cart","preview_order","place_order","track_order","cancel_order"}
    assert rpc(client,h,"add_to_cart",{"quantity":0}).json()["result"]["isError"]
def test_cart_confirmation_isolation(client):
    h=user(client); other=user(client); dish,_=safe_dish()
    assert client.post("/api/cart/items",headers=h,json={"dish_id":dish,"quantity":1}).status_code==200
    preview=client.post("/api/orders/preview",headers=h).json()
    conf=preview["confirmation_id"]
    assert client.post("/api/orders",headers=other,json={"confirmation_id":conf}).status_code==409
    assert client.put("/api/cart/items/"+dish,headers=h,json={"quantity":2}).status_code==200
    assert client.post("/api/orders",headers=h,json={"confirmation_id":conf}).status_code==409
    conf=client.post("/api/orders/preview",headers=h).json()["confirmation_id"]
    placed=client.post("/api/orders",headers=h,json={"confirmation_id":conf})
    assert placed.status_code==200
    oid=placed.json()["id"]
    assert client.post("/api/orders",headers=h,json={"confirmation_id":conf}).status_code==409
    assert client.get("/api/orders/"+oid,headers=other).status_code==404
def test_expired(client):
    h=user(client); d,_=safe_dish()
    client.post("/api/cart/items",headers=h,json={"dish_id":d,"quantity":1})
    conf=client.post("/api/orders/preview",headers=h).json()["confirmation_id"]
    from backend.db import Confirmation,now
    from datetime import timedelta
    with Session.begin() as db: db.get(Confirmation,conf).expires_at=now()-timedelta(seconds=1)
    assert client.post("/api/orders",headers=h,json={"confirmation_id":conf}).status_code==409
def test_policy():
    D=lambda typ,j,a:type("D",(),dict(veg_type=typ,jain_friendly=j,allergens=a))()
    P=lambda typ,a:type("P",(),dict(diet=typ,allergens=a))()
    assert not policy.permitted(D("nonveg",False,[]),P("veg",[]))
    assert not policy.permitted(D("veg",False,[]),P("jain",[]))
    assert not policy.permitted(D("egg",False,[]),P("veg",[]))
    assert policy.permitted(D("egg",False,[]),P("eggetarian",[]))
    assert not policy.permitted(D("veg",True,["Peanuts"]),P("veg",[" peanut "]))
    assert not policy.permitted(D("veg",True,None),P("veg",["peanut"]))
def test_budget_and_closed(client):
    h=user(client,budget=10); d,_=safe_dish()
    assert client.post("/api/cart/items",headers=h,json={"dish_id":d,"quantity":1}).status_code==422
    h=user(client)
    with Session() as db:
        closed=db.scalar(select(Dish).join(Restaurant).where(Restaurant.is_open.is_(False)))
        did=closed.external_id
    assert client.post("/api/cart/items",headers=h,json={"dish_id":did,"quantity":1}).status_code==409
def test_chat_confirmation(client):
    h=user(client)
    r=client.post("/api/agent/chat",headers=h,json={"text":"something spicy under 300"})
    events=[__import__("json").loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
    cid=next(e["data"] for e in events if e["type"]=="conversation")
    assert client.post("/api/agent/chat",headers=h,json={"text":"looks good","conversation_id":cid}).status_code==200
    assert client.get("/api/orders",headers=h).json()==[]
    client.post("/api/agent/chat",headers=h,json={"text":"make it two","conversation_id":cid})
    client.post("/api/agent/chat",headers=h,json={"text":"confirm order","conversation_id":cid})
    assert len(client.get("/api/orders",headers=h).json())==1
def test_eta():
    from types import SimpleNamespace as S
    assert policy.eta(S(prep_minutes=10),S(latitude=None,longitude=None))==25
