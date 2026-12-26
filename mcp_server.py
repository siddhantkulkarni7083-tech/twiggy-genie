from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel
import service

mcp = FastMCP("twiggy", stateless_http=True, json_response=True,
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

class Restaurant(BaseModel):
    id: str; name: str; cuisine: str; rating: float; matching_dishes: int; eta_minutes: int
class Dish(BaseModel):
    id: str; restaurant_id: str; name: str; veg_type: str; jain_friendly: bool; spice_level: int
    allergens: list[str]; price: float; rating: float; eta_minutes: int
class Menu(BaseModel):
    restaurant_id: str; name: str; is_open: bool; dishes: list[Dish]
class Item(BaseModel):
    dish_id: str; name: str; quantity: int; price: float; line_total: float
class Cart(BaseModel):
    items: list[Item]; total: float
class Preview(Cart):
    confirmation_id: str; expires_in_seconds: int; over_budget: bool; needs_high_value_confirmation: bool
class Order(BaseModel):
    order_id: str; status: str; total: float

def user(ctx: Context):
    header = ctx.request_context.request.headers.get("authorization", "")
    return service.get_user(header.removeprefix("Bearer ").strip())

@mcp.tool()
def search_restaurants(ctx: Context, city: str | None = None, cuisine: str | None = None, min_rating: float = 0,
                       max_price: float | None = None, max_eta: int | None = None, limit: int = 10) -> list[Restaurant]:
    """Open restaurants with dishes safe for this user."""
    return service.search_restaurants(user(ctx), city, cuisine, min_rating, max_price, max_eta, limit)

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> Menu:
    """Menu filtered by the user's diet and allergens."""
    return service.get_menu(user(ctx), restaurant_id)

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> Cart:
    """Add a dish. A negative quantity removes it."""
    return service.add_to_cart(user(ctx), dish_id, quantity)

@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Show the cart."""
    return service.view_cart(user(ctx))

@mcp.tool()
def preview_order(ctx: Context) -> Preview:
    """Preview the order and get a confirmation id. Show it to the user and wait for yes."""
    return service.preview_order(user(ctx))

@mcp.tool()
def place_order(ctx: Context, confirmation_id: str, confirm_high_value: bool = False) -> Order:
    """Place the order only after the user says yes. Above 2000 rupees, ask a second time."""
    return service.place_order(user(ctx), confirmation_id, confirm_high_value)

@mcp.tool()
def track_order(ctx: Context, order_id: str) -> Order:
    """Order status."""
    return service.track_order(user(ctx), order_id)

@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> Order:
    """Cancel an order that is not yet being prepared."""
    return service.cancel_order(user(ctx), order_id)
