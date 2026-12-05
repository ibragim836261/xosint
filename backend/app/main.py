import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from redis.asyncio import Redis as AsyncRedis

from app.api import router
from app.config import get_settings
from app.db import Base, SessionLocal, engine
from app.models import User  # noqa: F401 — registers ORM metadata
from app.oauth import router as oauth_router
from app.security import hash_password

settings = get_settings()
settings.production_check()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("openscope")
web_root = Path(__file__).parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    if settings.admin_email and settings.admin_password:
        with SessionLocal() as db:
            admin = db.query(User).filter_by(email=settings.admin_email.lower()).first()
            if not admin:
                db.add(User(email=settings.admin_email.lower(), password_hash=hash_password(settings.admin_password), display_name="Administrator", role="admin"))
                db.commit()
                logger.info("Initial administrator account created")
    yield


app = FastAPI(title=settings.app_name, version="0.1.0", description="A privacy-conscious public-source intelligence platform", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])


@app.middleware("http")
async def rate_limit_and_security_headers(request: Request, call_next):
    if request.url.path != "/api/v1/health" and not request.url.path.startswith("/docs") and not request.url.path.startswith("/openapi.json"):
        client_ip = request.client.host if request.client else "unknown"
        key = "rate:" + client_ip
        try:
            redis = AsyncRedis.from_url(settings.redis_url, decode_responses=True)
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 60)
            await redis.aclose()
            if count > settings.requests_per_minute:
                return JSONResponse(status_code=429, content={"detail": "Request limit reached; retry in a minute"}, headers={"Retry-After": "60"})
        except Exception:
            logger.exception("Rate limit store unavailable")
            return JSONResponse(status_code=503, content={"detail": "Request limiter is temporarily unavailable"})
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else "no-cache"
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(web_root / "index.html")


app.include_router(router)
app.include_router(oauth_router, prefix="/api/v1")

