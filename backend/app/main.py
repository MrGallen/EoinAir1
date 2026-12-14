from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import (
    FRONTEND_ORIGINS,
    aerlingus_configured,
    duffel_configured,
    easyjet_configured,
    serpapi_configured,
)
from .routes.search import router as search_router

app = FastAPI(title="EoinAir API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(search_router, prefix="/api")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "providers": {
            "google_flights": True,
            "fast_flights": True,
            "swoop": True,
            "ryanair": True,
            "easyjet": easyjet_configured(),
            "aerlingus": aerlingus_configured(),
            "serpapi": serpapi_configured(),
            "duffel": duffel_configured(),
        },
    }
