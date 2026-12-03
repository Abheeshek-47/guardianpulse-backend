"""GuardianPulse backend. Run with:  uvicorn app.main:app --reload"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401  (registers tables)
from app.config import get_settings
from app.db import Base, engine
from app.routers import contacts_settings, device, events, location, pairing, summary, users
from app.services import llm, notify

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)  # simple for a student project; use Alembic migrations in production
    yield


app = FastAPI(title=get_settings().app_name, version="1.1.0", lifespan=lifespan,
              description="Backend for the GuardianPulse wrist fall detector. Interactive docs at /docs.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

for r in (users.router, pairing.router, location.router, events.router, contacts_settings.router, summary.router,
          device.router):
    app.include_router(r)


def _database_status() -> str:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ok"
    except Exception as e:  # unreachable or misconfigured database
        logging.getLogger("guardianpulse").warning("Database check failed: %s", e)
        return "error"


@app.get("/", include_in_schema=False)
def root():
    return {"service": get_settings().app_name, "docs": "/docs", "health": "/health"}


@app.get("/ping", tags=["system"])
def ping():
    """Tiny check that does not touch the database. Use it for keep-awake pings, so the free
    database is not woken up every few minutes for nothing."""
    return {"pong": True}


@app.get("/health", tags=["system"])
def health():
    """Shows which optional parts are live: database, the local model, FCM and Telegram (or dry-run)."""
    db_status = _database_status()
    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "database": {"kind": engine.dialect.name, "status": db_status},
        "llm": llm.health(),
        "fcm": "configured" if notify.fcm_configured() else "dry_run",
        "telegram": "configured" if notify.telegram_configured() else "dry_run",
    }
