import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.db import get_connection
from app.routes.auth import router as auth_router
from app.routes.ledger import router as ledger_router
from app.routes.onboarding import router as onboarding_router
from app.routes.splits import router as splits_router

app = FastAPI(title="PaySplit API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(onboarding_router)
app.include_router(splits_router)
app.include_router(ledger_router)

FRONTEND_INDEX = Path(__file__).resolve().parents[2] / "frontend" / "index.html"


@app.get("/", include_in_schema=False)
def serve_frontend():
    if not FRONTEND_INDEX.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Frontend file not found at {FRONTEND_INDEX}",
        )
    return FileResponse(FRONTEND_INDEX)


@app.get("/health")
def health_check():
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.fetchone()
        return {"status": "ok", "database": "connected"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database connection failed: {exc}")