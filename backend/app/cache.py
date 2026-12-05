"""Short-lived, per-user cache for non-sensitive public-source searches."""
import hashlib
import json

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Integration
from app.modules.privacy import contains_personal_identifier

CACHE_TTL_SECONDS = 900
NEVER_CACHE = {"email_exposure", "breach_notification", "phone_directory", "image_reverse"}
PROVIDER_DEPENDENCIES = {"company": ("brave",), "web_mentions": ("brave",), "website": ("playwright",)}
NON_CACHEABLE_STATES = {"not_configured", "disabled", "unavailable", "limited"}


def search_cache_key(db: Session, user_id: str, module: str, target: str) -> str | None:
    if module in NEVER_CACHE or contains_personal_identifier(target):
        return None
    dependencies = PROVIDER_DEPENDENCIES.get(module, ())
    rows = {row.provider: row for row in db.query(Integration).filter(Integration.provider.in_(dependencies)).all()} if dependencies else {}
    settings = get_settings()
    config_fingerprint = []
    for provider in dependencies:
        row = rows.get(provider)
        env_secret = getattr(settings, f"{provider}_search_api_key", "") if provider == "brave" else ""
        if provider == "playwright":
            env_secret = f"{settings.playwright_engine}:{settings.playwright_channel}"
        config_fingerprint.append((provider, row.enabled if row else True, row.encrypted_config if row else "", hashlib.sha256(env_secret.encode()).hexdigest()))
    raw = json.dumps([str(user_id), module, target.strip().casefold(), config_fingerprint], separators=(",", ":"))
    return "search-cache:v1:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def read_cached_results(redis, key: str) -> list[dict] | None:
    cached = redis.get(key)
    if not cached:
        return None
    try:
        result = json.loads(cached)
    except (TypeError, json.JSONDecodeError):
        return None
    return result if isinstance(result, list) else None


def cache_results(redis, key: str, results: list[dict]) -> bool:
    if not results:
        return False
    states = {item.get("status") for item in results if item.get("kind") == "module_status"}
    if states & NON_CACHEABLE_STATES:
        return False
    redis.setex(key, CACHE_TTL_SECONDS, json.dumps(results, ensure_ascii=False, separators=(",", ":")))
    return True
