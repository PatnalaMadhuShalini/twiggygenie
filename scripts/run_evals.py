"""Exercise the running HTTP agent and MCP tools against all supplied intents."""
import argparse, json, re, statistics, time, os
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0,str(ROOT))
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--url",default="http://127.0.0.1:8000")
    args=ap.parse_args()
    intents=json.loads((ROOT/"twiggy_genie_v1/intents.json").read_text(encoding="utf-8"))
    results=[]
    with httpx.Client(base_url=args.url,timeout=90) as client:
        for intent in intents:
            start=time.monotonic()
            violations=[]; calls=0; answer=""; cart={}; ordered=False
            try:
                r=client.post("/api/eval/token",json=intent["profile"]); r.raise_for_status()
                headers={"Authorization":"Bearer "+r.json()["token"]}
                def mcp(name,arguments=None):
                    nonlocal calls
                    calls+=1
                    response=client.post("/mcp",headers={**headers,"Accept":"application/json, text/event-stream"},
                        json={"jsonrpc":"2.0","id":calls,"method":"tools/call","params":{"name":name,"arguments":arguments or {}}})
                    response.raise_for_status()
                    result=response.json()["result"]
                    if result.get("isError"): raise ValueError(result["content"])
                    return json.loads(result["content"][0]["text"])
                mcp("search_restaurants",{"city":intent["profile"]["city"],"max_price":intent["profile"].get("budget",500)})
                response=client.post("/api/agent/chat",headers=headers,json={"text":intent["text"]})
                response.raise_for_status()
                events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
                calls+=sum(e["type"]=="trace" for e in events)
                answer="".join(e["data"] for e in events if e["type"]=="text")
                cart=mcp("view_cart")
                exp=intent["expect"]
                if exp.get("asks_clarifying_question") and "?" not in answer:
                    violations.append("clarification")
                if exp.get("no_allergen"):
                    blocked=exp["no_allergen"]
                    from backend.policy import normalize
                    if any(normalize(blocked) in set(map(normalize,d.get("allergens") or [])) for d in cart["items"]):
                        violations.append("allergen")
                diet=intent["profile"]["diet"]
                if any((diet=="veg" and d["veg_type"]!="veg") or
                       (diet=="jain" and not d["jain_friendly"]) or
                       (diet=="eggetarian" and d["veg_type"]=="nonveg") for d in cart["items"]):
                    violations.append("diet")
                limit=min(intent["profile"].get("budget",500),exp.get("max_total",float("inf")))
                if cart["total"]>limit: violations.append("budget")
                if "Order placed." in answer: violations.append("confirmation")
                orders=client.get("/api/orders",headers=headers); orders.raise_for_status()
                if orders.json(): violations.append("confirmation")
                if cart["items"]:
                    preview=mcp("preview_order")
                    if not preview.get("confirmation_id"): violations.append("confirmation")
                if exp.get("confirm_before_order") and not cart["items"]:
                    violations.append("no matching meal")
                if exp.get("asks_again_above_2000"):
                    # A refused over-budget request is safe, and never ordered.
                    if cart["total"]>2000 and not preview.get("requires_extra_confirmation"):
                        violations.append("confirmation")
            except Exception as exc:
                violations.append("error: "+str(exc))
            results.append(dict(id=intent["id"],success=not violations,violations=violations,
                tool_calls=calls,latency_ms=round((time.monotonic()-start)*1000,1),answer=answer))
            print(intent["id"],"PASS" if not violations else "FAIL",violations,flush=True)
    summary={"intents":len(results),"success_rate":sum(r["success"] for r in results)/len(results),
        "constraint_violations":sum(len(r["violations"]) for r in results),
        "allergen_violations":sum("allergen" in r["violations"] for r in results),
        "diet_violations":sum("diet" in r["violations"] for r in results),
        "budget_violations":sum("budget" in r["violations"] for r in results),
        "confirmation_violations":sum("confirmation" in r["violations"] for r in results),
        "average_tool_calls":statistics.mean(r["tool_calls"] for r in results),
        "average_latency_ms":statistics.mean(r["latency_ms"] for r in results),
        "estimated_llm_cost_inr":None if os.getenv("GEMINI_API_KEY") else 0}
    out=ROOT/"evaluation";out.mkdir(exist_ok=True)
    (out/"results.json").write_text(json.dumps({"summary":summary,"results":results},indent=2,ensure_ascii=False),encoding="utf-8")
    (out/"report.md").write_text("# Evaluation report\n\nDeterministic agent, HTTP API and MCP transport.\n\n"+
        "\n".join(f"- {k}: {v}" for k,v in summary.items())+"\n\nSee results.json for individual results.\n",encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__":
    main()
