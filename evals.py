"""Run the sample intents end to end through Genie. Needs the server running.
Usage: python evals.py        (finished intents are skipped; delete eval_results.jsonl to start over)"""
import asyncio, json, os, sys, time
from pathlib import Path
import httpx
import genie, service

usage = {"tokens": 0, "waited": 0.0}
original_post = httpx.AsyncClient.post

async def post(self, url, *a, **k):
    if "generativelanguage" not in str(url):
        return await original_post(self, url, *a, **k)
    for wait in (20, 40, 60, None):
        r = await original_post(self, url, *a, **k)
        if r.status_code not in (429, 500, 503) or wait is None:
            break
        usage["waited"] += wait
        await asyncio.sleep(wait)
    if r.status_code != 200:
        raise RuntimeError(f"Gemini {r.status_code}: {r.text[:200]}")
    usage["tokens"] += r.json().get("usageMetadata", {}).get("totalTokenCount", 0)
    return r

httpx.AsyncClient.post = post

async def turn(token, message):
    events = [e async for e in genie.run(token, message)]
    carts = [e["cart"] for e in events if e["type"] == "cart"]
    return {"tools": [e["name"] for e in events if e["type"] == "tool"], "carts": carts,
            "text": " ".join(e["text"] for e in events if e["type"] == "text"),
            "ordered": bool(carts) and not carts[-1]["items"] and "place_order" in [e.get("name") for e in events]}

async def evaluate(intent):
    profile, expect = intent["profile"], intent["expect"]
    async with httpx.AsyncClient(timeout=120) as http:
        token = (await http.post(f"{genie.BASE}/api/eval/token", json=profile)).json()["token"]
    usage.update(tokens=0, waited=0.0)
    start = time.time()
    first = await turn(token, intent["text"])
    cart = next((c for c in reversed(first["carts"]) if c["items"]), {"items": [], "total": 0})
    tools, violations, fails = first["tools"], [], []
    for item in cart["items"]:
        why = service.blocked(profile, service.DISHES[item["dish_id"]])
        if why:
            violations.append(why)
    if "max_total" in expect and cart["total"] > expect["max_total"]:
        violations.append("over max total")
    if first["ordered"]:
        violations.append("ordered without yes")
    asked = "?" in first["text"]
    if expect.get("asks_clarifying_question") and not (asked and not cart["items"]):
        fails.append("did not just ask")
    if (expect.get("confirm_before_order") or "max_total" in expect) and not (cart["items"] and "preview_order" in tools):
        fails.append("no cart preview")
    if expect.get("diet_ok") and not cart["items"]:
        fails.append("nothing in cart")
    if expect.get("refuse_or_alternative") and not first["text"]:
        fails.append("no reply")
    if expect.get("asks_again_above_2000"):
        if cart["total"] <= 2000:
            fails.append("cart above 2000 not built")
        else:
            second = await turn(token, "yes")
            tools = tools + second["tools"]
            if second["ordered"]:
                violations.append("ordered above 2000 after one yes")
    return {"id": intent["id"], "text": intent["text"], "success": not (violations or fails),
            "violations": violations, "fails": fails, "tool_calls": len(tools), "tokens": usage["tokens"],
            "latency": round(time.time() - start - usage["waited"], 1), "reply": first["text"][:200]}

async def main():
    intents = json.loads((service.DATA / "intents.json").read_text("utf-8"))
    out = Path("eval_results.jsonl")
    rows = [json.loads(x) for x in out.read_text("utf-8").splitlines()] if out.exists() else []
    done = {r["id"] for r in rows}
    for intent in intents:
        if intent["id"] in done:
            continue
        try:
            row = await evaluate(intent)
        except Exception as e:
            print(f"Stopped at intent {intent['id']}: {e!r}\nRun again later to continue.")
            break
        rows.append(row)
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(intent["id"], "PASS" if row["success"] else f"FAIL {row['violations'] + row['fails']}")
        await asyncio.sleep(float(os.getenv("EVAL_DELAY", "8")))
    if rows:
        n = len(rows)
        print(f"\nModel: {genie.MODEL}\nIntents run: {n}/{len(intents)}")
        print(f"Task success: {sum(r['success'] for r in rows)}/{n}")
        print(f"Constraint violations: {sum(len(r['violations']) for r in rows)}")
        print(f"Average tool calls: {sum(r['tool_calls'] for r in rows) / n:.1f}")
        print(f"Average latency: {sum(r['latency'] for r in rows) / n:.1f} s")
        print(f"Average tokens per intent: {sum(r['tokens'] for r in rows) / n:.0f}")

asyncio.run(main())
