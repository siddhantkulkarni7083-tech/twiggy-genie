from contextlib import asynccontextmanager
from typing import Literal
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import service
from genie import router
from account import router as account_router
from mcp_server import mcp

mcp_app = mcp.streamable_http_app()

@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield

app = FastAPI(title="Twiggy Genie AI", lifespan=lifespan)

class Profile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = []
    city: str
    budget: float | None = None

@app.middleware("http")
async def require_token(request: Request, call_next):
    if request.url.path.startswith("/mcp"):
        try:
            service.get_user(request.headers.get("authorization", "").removeprefix("Bearer ").strip())
        except ValueError:
            return JSONResponse({"detail": "Invalid token"}, status_code=401)
    return await call_next(request)

@app.post("/api/eval/token")
def eval_token(profile: Profile):
    return {"token": service.create_user(profile.model_dump())}

@app.get("/health")
def health():
    return {"status": "healthy", "restaurants": len(service.RESTAURANTS), "dishes": len(service.DISHES)}

app.include_router(router)  # Genie page and chat
app.include_router(account_router)
app.mount("/", mcp_app)  # serves /mcp
