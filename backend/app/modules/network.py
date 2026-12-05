import asyncio
import socket
import ssl
from datetime import datetime, timezone

import dns.resolver


async def resolve_records(host: str) -> dict:
    output: dict[str, list[str]] = {}
    resolver = dns.resolver.Resolver(configure=True)
    resolver.timeout = 3
    resolver.lifetime = 4
    for record_type in ("A", "AAAA", "MX", "NS", "TXT"):
        try:
            answer = await asyncio.to_thread(resolver.resolve, host, record_type, raise_on_no_answer=False)
            if answer.rrset:
                values = [str(item).strip('"') for item in answer]
                output[record_type] = values[:20]
        except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN, dns.resolver.NoNameservers, dns.exception.Timeout, OSError):
            output[record_type] = []
    return output


def tls_certificate(host: str) -> dict:
    context = ssl.create_default_context()
    with socket.create_connection((host, 443), timeout=5) as raw:
        with context.wrap_socket(raw, server_hostname=host) as secured:
            cert = secured.getpeercert()
    not_after_raw = cert.get("notAfter")
    not_after = datetime.strptime(not_after_raw, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc) if not_after_raw else None
    return {
        "subject": [[list(item) for item in group] for group in cert.get("subject", [])],
        "issuer": [[list(item) for item in group] for group in cert.get("issuer", [])],
        "not_before": cert.get("notBefore"),
        "not_after": not_after.isoformat() if not_after else None,
        "days_remaining": (not_after - datetime.now(timezone.utc)).days if not_after else None,
        "san": [value for kind, value in cert.get("subjectAltName", []) if kind == "DNS"][:40],
    }

