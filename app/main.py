"""ASGI entry point composing HTTP routes and middleware."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import settings
from app.endpoints import admin, auth, chat, faq, health, manager, tickets
from app.middleware import configure_middleware


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Expose the application lifecycle without implicit schema mutations."""
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)
configure_middleware(app)
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(faq.router)
app.include_router(chat.router)
app.include_router(tickets.router)
app.include_router(manager.router)
app.include_router(admin.router)
