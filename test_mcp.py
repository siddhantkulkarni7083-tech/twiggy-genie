import asyncio
import sys
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


async def main():
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    token = httpx.post(f"{BASE}/api/eval/token", json=profile).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    async with streamablehttp_client(f"{BASE}/mcp", headers=headers) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("TOOLS:", [t.name for t in (await session.list_tools()).tools])

            async def call(name, **args):
                result = await session.call_tool(name, args)
                print(f"\n{name}: {'ERROR' if result.isError else 'OK'}")
                print(result.content[0].text[:300] if result.content else "(empty)")
                return result.structuredContent

            await call("search_restaurants", max_price=300)
            await call("get_menu", restaurant_id="R001")
            await call("add_to_cart", dish_id="D0001")
            await call("view_cart")
            print("\n--- next call SHOULD fail ---")
            await call("place_order", confirmation_id="fake")
            preview = await call("preview_order")
            order = await call("place_order", confirmation_id=preview["confirmation_id"])
            await call("track_order", order_id=order["order_id"])
            await call("cancel_order", order_id=order["order_id"])


asyncio.run(main())
