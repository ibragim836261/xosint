import logging
from datetime import datetime, timezone
from uuid import UUID

from app.cache import cache_results, read_cached_results, search_cache_key
from app.db import SessionLocal
from app.models import SearchRecord, User
from app.modules.collectors import run_module
from app.notifications import completion_message, notify_telegram
from app.queue import redis_connection
from app.security import decrypt_secret

logger = logging.getLogger("openscope.worker")


def run_search(search_id: str) -> None:
    """RQ worker entry point. Search targets are decrypted only while a job is running."""
    import asyncio

    db = SessionLocal()
    try:
        record = db.get(SearchRecord, UUID(search_id))
        if not record:
            logger.warning("Search job missing id=%s", search_id)
            return
        owner = db.get(User, record.user_id)
        telegram_chat_id = owner.telegram_user_id if owner and owner.is_active else None
        record.status = "running"
        record.started_at = datetime.now(timezone.utc)
        db.commit()
        target = decrypt_secret(record.target_ciphertext) if record.target_ciphertext else record.target_label
        try:
            key = search_cache_key(db, str(record.user_id), record.module, target)
            cached = None
            if key:
                try:
                    cached = read_cached_results(redis_connection(), key)
                except Exception as exc:
                    logger.warning("Search cache read failed error_type=%s", type(exc).__name__)
            if cached is not None:
                results = cached
                logger.info("Search result cache hit id=%s", search_id)
            else:
                results = asyncio.run(run_module(db, record.module, target))
                if key:
                    try:
                        cache_results(redis_connection(), key, results)
                    except Exception as exc:
                        logger.warning("Search cache write failed error_type=%s", type(exc).__name__)
            states = [item.get("status") for item in results if item.get("kind") == "module_status"]
            record.results = results
            record.status = "partial" if any(state in {"not_configured", "disabled", "unavailable", "limited"} for state in states) else "completed"
            record.error_summary = None
        except Exception as exc:
            logger.error("Search failed id=%s module=%s error_type=%s", search_id, record.module, type(exc).__name__)
            record.status = "failed"
            record.error_summary = f"Search failed: {type(exc).__name__}"
        finally:
            record.target_ciphertext = None
            record.completed_at = datetime.now(timezone.utc)
            db.commit()
        if telegram_chat_id:
            asyncio.run(notify_telegram(telegram_chat_id, completion_message(record)))
    finally:
        db.close()

