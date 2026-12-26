"""All business rules and guardrails. REST, MCP and Genie must go through here."""
import hashlib, json, math, os, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path

BASE = Path(__file__).parent
DATA = BASE / "data folder" / "twiggy_genie_v1"
DB = os.getenv("DB_PATH", str(BASE / "twiggy.db"))
TTL, HIGH_VALUE = 600, 2000

RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text("utf-8"))}
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text("utf-8"))}

@contextmanager
def db():
    con = sqlite3.connect(DB, timeout=10)
    try:
        with con:
            yield con
    finally:
        con.close()

with db() as c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, token TEXT UNIQUE, profile TEXT);
    CREATE TABLE IF NOT EXISTS cart(user_id INT, dish_id TEXT, qty INT, PRIMARY KEY(user_id, dish_id));
    CREATE TABLE IF NOT EXISTS confirmations(id TEXT PRIMARY KEY, user_id INT, cart_hash TEXT, expires REAL, used INT DEFAULT 0);
    CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, user_id INT, items TEXT, total REAL, created REAL, cancelled INT DEFAULT 0);
    """)

def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def create_user(profile):
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.execute("INSERT INTO users(token, profile) VALUES(?,?)", (_hash(token), json.dumps(profile)))
    return token

def get_user(token):
    with db() as c:
        row = c.execute("SELECT id, profile FROM users WHERE token=?", (_hash(token),)).fetchone()
    if not row:
        raise ValueError("Invalid token")
    return {"id": row[0], **json.loads(row[1])}

def blocked(user, d):
    """Why this user must not get this dish, or None."""
    bad = set(d["allergens"]) & {a.lower().strip().replace(" ", "_") for a in user["allergens"]}
    if bad:
        return "contains allergen: " + ", ".join(sorted(bad))
    diet = user["diet"]
    allowed = {"veg": ["veg"], "jain": ["veg"], "eggetarian": ["veg", "egg"], "nonveg": ["veg", "egg", "nonveg"]}[diet]
    if d["veg_type"] not in allowed or (diet == "jain" and not d["jain_friendly"]):
        return f"not allowed for {diet} diet"
    return None

def _eta(user, r, prep):
    # No address yet: use the centre of the user's city.
    same = [x for x in RESTAURANTS.values() if x["city"].lower() == user["city"].lower()] or [r]
    lat = user.get("lat") or sum(x["lat"] for x in same) / len(same)
    lng = user.get("lng") or sum(x["lng"] for x in same) / len(same)
    p1, p2 = math.radians(lat), math.radians(r["lat"])
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(r["lng"] - lng) / 2) ** 2
    return math.ceil(prep + 12742 * math.asin(math.sqrt(a)) / 25 * 60)  # 25 km/h

def _dish(user, d):
    r = RESTAURANTS[d["restaurant_id"]]
    keys = ("id", "restaurant_id", "name", "veg_type", "jain_friendly", "spice_level", "allergens", "price", "rating")
    return {**{k: d[k] for k in keys}, "eta_minutes": _eta(user, r, d["prep_minutes"])}

def search_restaurants(user, city=None, cuisine=None, min_rating=0, max_price=None, max_eta=None, limit=10):
    city = (city or user["city"]).lower()
    if cuisine and cuisine.lower() in ("jain", "veg", "vegetarian", "eggetarian", "nonveg", "non-veg"):
        cuisine = None  # a diet, not a cuisine: the profile already filters it
    out = []
    for r in RESTAURANTS.values():
        if (r["city"].lower() != city or not r["is_open"] or r["rating"] < min_rating
                or (cuisine and cuisine.lower() not in r["cuisine"].lower())):
            continue
        fits = [x for x in (_dish(user, d) for d in DISHES.values()
                            if d["restaurant_id"] == r["id"] and not blocked(user, d))
                if (max_price is None or x["price"] <= max_price) and (max_eta is None or x["eta_minutes"] <= max_eta)]
        if fits:  # description is never returned: it may contain prompt injections
            out.append({"id": r["id"], "name": r["name"], "cuisine": r["cuisine"], "rating": r["rating"],
                        "matching_dishes": len(fits), "eta_minutes": min(x["eta_minutes"] for x in fits)})
    return sorted(out, key=lambda x: -x["rating"])[:limit]

def get_menu(user, restaurant_id):
    r = RESTAURANTS.get(restaurant_id)
    if not r:
        raise ValueError("Restaurant not found")
    dishes = [_dish(user, d) for d in DISHES.values() if d["restaurant_id"] == restaurant_id and not blocked(user, d)]
    return {"restaurant_id": restaurant_id, "name": r["name"], "is_open": r["is_open"], "dishes": dishes}

def view_cart(user):
    with db() as c:
        rows = c.execute("SELECT dish_id, qty FROM cart WHERE user_id=? ORDER BY dish_id", (user["id"],)).fetchall()
    items = [{"dish_id": i, "name": DISHES[i]["name"], "quantity": q, "price": DISHES[i]["price"],
              "line_total": DISHES[i]["price"] * q} for i, q in rows]
    return {"items": items, "total": sum(x["line_total"] for x in items)}

def add_to_cart(user, dish_id, quantity=1):
    """Positive quantity adds, negative removes."""
    d = DISHES.get(dish_id)
    if not d:
        raise ValueError("Dish not found")
    if quantity == 0 or abs(quantity) > 50:
        raise ValueError("Quantity must be between -50 and 50, not 0")
    if quantity > 0:
        if blocked(user, d):
            raise ValueError("Blocked: " + blocked(user, d))
        if not RESTAURANTS[d["restaurant_id"]]["is_open"]:
            raise ValueError("Restaurant is closed")
    with db() as c:
        others = c.execute("SELECT dish_id FROM cart WHERE user_id=?", (user["id"],)).fetchall()
        if quantity > 0 and any(DISHES[i]["restaurant_id"] != d["restaurant_id"] for (i,) in others):
            raise ValueError("Cart has another restaurant's dishes. Remove them first.")
        c.execute("INSERT INTO cart VALUES(?,?,?) ON CONFLICT(user_id, dish_id) DO UPDATE SET qty=qty+excluded.qty",
                  (user["id"], dish_id, quantity))
        c.execute("DELETE FROM cart WHERE qty<=0")
    return view_cart(user)

def _cart_hash(cart):
    return _hash(json.dumps([(x["dish_id"], x["quantity"]) for x in cart["items"]]))

def _check(user, cart):
    if not cart["items"]:
        raise ValueError("Cart is empty")
    for x in cart["items"]:
        d = DISHES[x["dish_id"]]
        if blocked(user, d) or not RESTAURANTS[d["restaurant_id"]]["is_open"]:
            raise ValueError(f"Cannot order {d['name']}")

def preview_order(user):
    cart = view_cart(user)
    _check(user, cart)
    cid = secrets.token_urlsafe(12)
    with db() as c:
        c.execute("INSERT INTO confirmations(id, user_id, cart_hash, expires) VALUES(?,?,?,?)",
                  (cid, user["id"], _cart_hash(cart), time.time() + TTL))
    budget = user.get("budget")
    return {**cart, "confirmation_id": cid, "expires_in_seconds": TTL,
            "over_budget": bool(budget and cart["total"] > budget),
            "needs_high_value_confirmation": cart["total"] > HIGH_VALUE}

def place_order(user, confirmation_id, confirm_high_value=False):
    cart = view_cart(user)
    _check(user, cart)
    if cart["total"] > HIGH_VALUE and not confirm_high_value:
        raise ValueError("Total is above 2000. Ask the user again, then set confirm_high_value=true.")
    oid = "O" + secrets.token_hex(6)
    with db() as c:
        used = c.execute("UPDATE confirmations SET used=1 WHERE id=? AND user_id=? AND cart_hash=? AND used=0 AND expires>?",
                         (confirmation_id, user["id"], _cart_hash(cart), time.time())).rowcount
        if not used:
            raise ValueError("Invalid, expired or used confirmation id. Call preview_order again.")
        c.execute("INSERT INTO orders(id, user_id, items, total, created) VALUES(?,?,?,?,?)",
                  (oid, user["id"], json.dumps(cart["items"]), cart["total"], time.time()))
        c.execute("DELETE FROM cart WHERE user_id=?", (user["id"],))
    return track_order(user, oid)

def track_order(user, order_id):
    with db() as c:
        row = c.execute("SELECT total, created, cancelled FROM orders WHERE id=? AND user_id=?",
                        (order_id, user["id"])).fetchone()
    if not row:
        raise ValueError("Order not found")
    stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    status = "CANCELLED" if row[2] else stages[min(int((time.time() - row[1]) // 60), 4)]  # 1 min per stage
    return {"order_id": order_id, "status": status, "total": row[0]}

def cancel_order(user, order_id):
    if track_order(user, order_id)["status"] not in ("PLACED", "ACCEPTED"):
        raise ValueError("Order can no longer be cancelled")
    with db() as c:
        c.execute("UPDATE orders SET cancelled=1 WHERE id=? AND user_id=?", (order_id, user["id"]))
    return track_order(user, order_id)
