"""OpsLens FastAPI application entrypoint."""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api import agents_router, analytics_router, tickets_router
from backend.database import SessionLocal, init_db, seed_if_empty


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite schema and load sample data on first startup."""
    init_db()
    with SessionLocal() as db:
        seed_if_empty(db)
    yield


app = FastAPI(
    title="OpsLens API",
    description="Workflow intelligence, cost estimation, and agentic support automation API.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(analytics_router)
app.include_router(tickets_router)
app.include_router(agents_router)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Simple liveness endpoint."""
    return {"status": "ok"}


def start() -> None:
    """Run the OpsLens FastAPI development server."""
    import uvicorn

    uvicorn.run("backend.main:app", host="localhost", port=8000, reload=True)


if __name__ == "__main__":
    start()

