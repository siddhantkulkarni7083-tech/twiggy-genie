"""Sign up, log in, profile and the REST commerce routes. All rules stay in service.py."""
import hashlib, hmac, json, secrets, sqlite3
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
import service

with service.db() as c:
    c.execute("CREATE TABLE IF NOT EXISTS accounts(email TEXT PRIMARY KEY, salt TEXT, password TEXT, user_id INT)")

router = APIRouter(prefix="/api")
bearer = HTTPBearer()

class Profile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = []
    city: str
    budget: float | None = None
    address: str = ""
    lat: float | None = None
    lng: float | None = None

class Login(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=8)

class Signup(Login):
    profile: Profile

class CartItem(BaseModel):
    dish_id: str
    quantity: int = 1

class Place(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False

def hash_password(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

def register(email, password, profile):
    salt = secrets.token_hex(16)
    token = secrets.token_urlsafe(32)
    try:
        with service.db() as c:
            uid = c.execute("INSERT INTO users(token, profile) VALUES(?,?)",
                            (service._hash(token), json.dumps(profile))).lastrowid
            c.execute("INSERT INTO accounts VALUES(?,?,?,?)",
                      (email.lower().strip(), salt, hash_password(password, salt), uid))
    except sqlite3.IntegrityError:
        raise ValueError("Email already registered")
    return token

def sign_in(email, password):
    with service.db() as c:
        row = c.execute("SELECT salt, password, user_id FROM accounts WHERE email=?",
                        (email.lower().strip(),)).fetchone()
        if not row or not hmac.compare_digest(row[1], hash_password(password, row[0])):
            raise ValueError("Wrong email or password")
        token = secrets.token_urlsafe(32)  # a new login replaces the old token
        c.execute("UPDATE users SET token=? WHERE id=?", (service._hash(token), row[2]))
    return token

def run(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(400, str(e))

def current_user(cred: HTTPAuthorizationCredentials = Depends(bearer)):
    try:
        return service.get_user(cred.credentials)
    except ValueError:
        raise HTTPException(401, "Invalid token")

@router.post("/signup")
def signup(body: Signup):
    return {"token": run(register, body.email, body.password, body.profile.model_dump())}

@router.post("/login")
def login(body: Login):
    return {"token": run(sign_in, body.email, body.password)}

@router.get("/profile")
def get_profile(user=Depends(current_user)):
    return user

@router.put("/profile")
def put_profile(body: Profile, user=Depends(current_user)):
    with service.db() as c:
        c.execute("UPDATE users SET profile=? WHERE id=?", (json.dumps(body.model_dump()), user["id"]))
    return body

@router.get("/restaurants")
def restaurants(cuisine: str | None = None, min_rating: float = 0, max_price: float | None = None,
                max_eta: int | None = None, limit: int = 10, user=Depends(current_user)):
    return run(service.search_restaurants, user, None, cuisine, min_rating, max_price, max_eta, limit)

@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user=Depends(current_user)):
    return run(service.get_menu, user, restaurant_id)

@router.get("/cart")
def cart(user=Depends(current_user)):
    return run(service.view_cart, user)

@router.post("/cart")
def add(body: CartItem, user=Depends(current_user)):
    return run(service.add_to_cart, user, body.dish_id, body.quantity)

@router.post("/orders/preview")
def preview(user=Depends(current_user)):
    return run(service.preview_order, user)

@router.post("/orders")
def place(body: Place, user=Depends(current_user)):
    return run(service.place_order, user, body.confirmation_id, body.confirm_high_value)

@router.get("/orders/{order_id}")
def track(order_id: str, user=Depends(current_user)):
    return run(service.track_order, user, order_id)

@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, user=Depends(current_user)):
    return run(service.cancel_order, user, order_id)
