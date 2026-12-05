from datetime import datetime, timezone
from typing import Any


def finding(
    *,
    source: str,
    url: str,
    title: str,
    confidence: float,
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "source": source,
        "url": url,
        "title": title,
        "evidence": evidence or {},
        "confidence": round(max(0.0, min(1.0, confidence)), 2),
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }


def module_status(module: str, status: str, message: str, *, source: str | None = None) -> dict[str, Any]:
    return {
        "kind": "module_status",
        "module": module,
        "status": status,
        "message": message,
        "source": source,
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }

