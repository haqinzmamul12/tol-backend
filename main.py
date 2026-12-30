"""FastAPI backend for Telecom Order Lifecycle."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes.auth import router as auth_router
from api.routes.order import router as order_router
from api.routes.comment import router as comment_router
from api.routes.ingestion import router as ingestion_router
from api.routes.processing import router as processing_router

app = FastAPI(
    title="Telecom Order Lifecycle API",
    description="Backend API for telecom order management",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/api/v1")
app.include_router(order_router, prefix="/api/v1")
app.include_router(comment_router, prefix="/api/v1")
app.include_router(ingestion_router, prefix="/api/v1")
app.include_router(processing_router, prefix="/api/v1")


@app.get("/")
def root():
    return {"message": "API is running"}


@app.get("/health")
def health():
    return {"status": "okay"}