"""Cross-client notifications for completed jobs."""
import logging

import httpx

from app.config import get_settings

log = logging.getLogger("openscope.notifications")


def completion_message(record) -> str:
    lines = [f"Search {record.status}: {record.module} · {record.target_label}"]
    for item in (record.results or [])[:8]:
        title = str(item.get("title") or item.get("message") or item.get("status") or "Finding")[:180]
        confidence = item.get("confidence")
        if isinstance(confidence, (int, float)):
            title += f" · {round(confidence * 100)}% confidence"
        url = item.get("url")
        if isinstance(url, str) and url.startswith("https://"):
            title += f"\n{url[:350]}"
        lines.append(f"• {title}")
    lines.extend([f"\nPDF: /report {record.id} pdf", f"JSON: /report {record.id} json"])
    return "\n".join(lines)[:3900]


async def notify_telegram(chat_id: int, message: str) -> None:
    token = get_settings().telegram_bot_token
    if not token:
        return
    try:
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            response = await client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": message, "disable_web_page_preview": True},
            )
            response.raise_for_status()
            if not response.json().get("ok"):
                raise RuntimeError("Telegram did not accept the notification")
    except Exception as exc:
        log.warning("Telegram completion notification failed error_type=%s", type(exc).__name__)
