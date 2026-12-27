"""Genie conversational orchestration. Commerce operations use the MCP handlers."""
import json, re
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from .db import *
from . import commerce as c, policy

class Conversation(Entity, Base):
    __tablename__="conversations"
    user_id=mapped_column(ForeignKey("users.id"),index=True)
    state=mapped_column(JSON,default=dict)
    created_at=mapped_column(DateTime,default=now)
class Message(Entity, Base):
    __tablename__="messages"
    conversation_id=mapped_column(ForeignKey("conversations.id"),index=True)
    role=mapped_column(String(20))
    text=mapped_column(String(8000))
    created_at=mapped_column(DateTime,default=now)
router=APIRouter(prefix="/api/agent")
class Chat(BaseModel):
    text: str=Field(min_length=1,max_length=4000)
    conversation_id: str|None=None

def owned(db,user,cid):
    conv=db.scalar(select(Conversation).where(Conversation.id==cid,Conversation.user_id==user))
    if not conv: raise HTTPException(404,"Conversation not found")
    return conv
def event(kind,data):
    return "data: "+json.dumps({"type":kind,"data":data},ensure_ascii=False)+"\n\n"
def explicit(text):
    return bool(re.fullmatch(r"(yes[, ]+)?(please )?(place (the |my )?order|confirm (the |my )?order|proceed with ordering)[.! ]*",text.strip(),re.I))
def validate_request(view, constraints):
    if not constraints: return
    if view["total"] > constraints["budget"]:
        raise HTTPException(422,"The full cart exceeds the requested budget. Update the cart first.")
    if constraints.get("eta") and view["eta"] > constraints["eta"]:
        raise HTTPException(422,"The full cart exceeds the requested delivery time.")
    pref=type("RequestPreference",(),{"diet":constraints.get("diet") or "nonveg","allergens":constraints.get("allergens",[])})()
    for item in view["items"]:
        dish=type("RequestDish",(),item)()
        if not policy.permitted(dish,pref):
            raise HTTPException(422,"The cart conflicts with your requested diet or allergens. Update the cart first.")

def respond(db,user,conv,text,call,plan=None):
    state=dict(conv.state or {})
    t=text.lower()
    if explicit(text):
        if not state.get("confirmation_id"): return "Please preview your cart before confirming."
        validate_request(call("view_cart"),state.get("constraints"))
        order=call("place_order",state["confirmation_id"],False)
        state.pop("confirmation_id",None); conv.state=state
        return "Order placed. Your order ID is "+order["id"]+"."
    if re.search(r"\b(looks good|maybe|okay|ok|show me more)\b",t):
        return "I have not placed an order. Say ‘Confirm order’ after reviewing the preview if you want to proceed."
    qty=1
    match=re.search(r"\b(?:make it|quantity(?: of)?|for|add|order)\s+(\d{1,2})\b",t)
    if match: qty=int(match.group(1))
    elif re.search(r"\b(two|twice|do)\b",t): qty=2
    elif re.search(r"\b(three|teen)\b",t): qty=3
    if re.search(r"\b(make it|quantity|change to|kar do)\b",t):
        cart=call("view_cart")
        if len(cart["items"])!=1: return "Which cart item should I change?"
        if not 1<=qty<=20: return "Please choose a quantity from 1 to 20."
        c.change_cart(db,user,cart["items"][0]["id"],qty,"set")
        call("view_cart")
        preview=call("preview_order")
        validate_request(preview["cart"],state.get("constraints"))
        state["confirmation_id"]=preview["confirmation_id"]; conv.state=state
        return "Updated the quantity. Please review the new total before confirming."
    if t.strip() in ("hi","hello","hey"):
        return "Tell me what you feel like eating, along with your budget or time limit."
    words=["spicy","jain","vegetarian","veg","chicken","paneer","biryani","dosa","curry","rice","dessert",
           "chinese","indian","lunch","dinner","egg","prawn","pizza","burger","light","food","thali","chaat"]
    relevant=[w for w in words if re.search(r"\b"+w+r"\b",t)]
    if not relevant and re.search(r"\b(something|nice|order|replace)\b",t):
        return "What kind of food would you like, and what is your budget?"
    p=c.prefs(db,user)
    blocked=list(p.allergens or [])
    for a in ("peanut","dairy","gluten","soy","egg","shellfish","tree nut"):
        if re.search(r"(?:no |without |allergic to |free of )"+a,t): blocked.append(a)
    cap=re.search(r"(?:under|below|budget(?: of)?|₹|rs\.?)\s*₹?\s*(\d+)",t)
    max_total=min(p.budget,float(cap.group(1))) if cap else p.budget
    time_limit=re.search(r"(\d+)\s*(?:min|minute)",t)
    eta=int(time_limit.group(1)) if time_limit else None
    key=next((w for w in ("chicken","paneer","biryani","dosa","prawn","egg","pizza","burger","curry","dessert","rice","thali","chaat") if w in relevant),None)
    cuisine="Chinese" if "chinese" in relevant else None
    if plan:
        blocked.extend(plan.allergens)
        cuisine=cuisine or plan.cuisine
        if plan.max_price: max_total=min(max_total,plan.max_price)
        if plan.max_eta: eta=min(eta or plan.max_eta,plan.max_eta)
    diet="jain" if "jain" in relevant else "veg" if "vegetarian" in relevant or "veg" in relevant else None
    if plan and plan.diet in ("veg","jain","eggetarian"):
        diet=diet or plan.diet
    prior=state.get("constraints") or {}
    if prior.get("diet"):
        ranks={"nonveg":0,"eggetarian":1,"veg":2,"jain":3}
        if not diet or ranks.get(prior["diet"],0)>ranks.get(diet,0): diet=prior["diet"]
    blocked=list(set(blocked+prior.get("allergens",[])))
    max_total=min(max_total,prior.get("budget",max_total))
    if prior.get("eta"): eta=min(eta or prior["eta"],prior["eta"])
    options=call("search_restaurants",None,cuisine,diet,blocked,max_total,None,None,eta)["restaurants"]
    candidates=[]
    for r in options:
        menu=call("get_menu",r["id"])["dishes"]
        for d in menu:
            if key and key not in d["name"].lower(): continue
            if eta and d["eta"]>eta: continue
            if d["price"]*qty*1.05+40>max_total: continue
            if diet and not policy.permitted(type("D",(),d)(),type("P",(),{"diet":diet,"allergens":blocked})()):
                continue
            if set(map(policy.normalize,blocked)).intersection(map(policy.normalize,d.get("allergens") or [])): continue
            if "spicy" in relevant and d["spice_level"]<3: continue
            candidates.append(d)
        if len(candidates)>=3: break
    if not candidates:
        return "I couldn't find a matching dish within those constraints. Would you like to change the dish or budget?"
    if re.search(r"\b(replace|instead)\b",t):
        old=call("view_cart")
        for item in old["items"]: c.change_cart(db,user,item["id"],0,"set")
    if not 1<=qty<=20: return "Please choose a quantity from 1 to 20."
    chosen=candidates[0]
    call("add_to_cart",chosen["id"],qty)
    preview=call("preview_order")
    constraints={"diet":diet,"allergens":blocked,"budget":max_total,"eta":eta}
    validate_request(preview["cart"],constraints)
    state["constraints"]=constraints
    state["confirmation_id"]=preview["confirmation_id"]; conv.state=state
    return f"I added {qty} × {chosen['name']} from {chosen['restaurant']}. Estimated total ₹{preview['cart']['total']:.2f}, about {preview['cart']['eta']} min. Review the cart and select Confirm order when ready."
@router.post("/chat")
def chat(req:Chat,user=Depends(lambda: None)):
    pass
# The dependency is installed after importing main to avoid circular initialization.
def install(current):
    router.routes.pop()
    @router.post("/chat")
    def chat(req:Chat,user=Depends(current)):
        from . import main
        with Session.begin() as db:
            conv=owned(db,user,req.conversation_id) if req.conversation_id else Conversation(user_id=user,state={})
            if not req.conversation_id: db.add(conv); db.flush()
            cid=conv.id
        from .provider import interpret
        plan,provider=interpret(req.text)
        def stream():
            traces=[]
            with Session.begin() as db:
                conv=owned(db,user,cid)
                db.add(Message(conversation_id=cid,role="user",text=req.text))
                handle=main.mcp_user.set(user)
                dbhandle=main.mcp_db.set(db)
                def call(name,*args):
                    # Use the same registered tool functions and shared transaction.
                    fn=getattr(main,name)
                    import inspect
                    # Tool handlers open their own transaction. Commit pending conversation
                    # changes only after tool execution; SQLite write locking requires this
                    # orchestration to avoid writes until tools have completed.
                    result=fn(*args)
                    traces.append({"tool":name})
                    return result
                try:
                    with db.begin_nested():
                        answer=respond(db,user,conv,req.text,call,plan)
                except HTTPException as e:
                    answer=str(e.detail)
                finally:
                    main.mcp_user.reset(handle)
                    main.mcp_db.reset(dbhandle)
                db.add(Message(conversation_id=cid,role="assistant",text=answer))
            yield event("conversation",cid)
            for trace in traces: yield event("trace",trace)
            for start in range(0,len(answer),24): yield event("text",answer[start:start+24])
            yield event("done",{})
        return StreamingResponse(stream(),media_type="text/event-stream",headers={"Cache-Control":"no-cache"})
    @router.get("/conversations")
    def conversations(user=Depends(current)):
        with Session() as db:
            return [{"id":x.id,"created_at":x.created_at.isoformat()} for x in db.scalars(select(Conversation).where(Conversation.user_id==user).order_by(Conversation.created_at.desc()))]
    @router.get("/conversations/{cid}")
    def messages(cid:str,user=Depends(current)):
        with Session() as db:
            owned(db,user,cid)
            return [{"role":m.role,"text":m.text} for m in db.scalars(select(Message).where(Message.conversation_id==cid).order_by(Message.created_at))]
