import asyncio
import ipaddress
import json
import re
from urllib.parse import quote, urljoin

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Integration
from app.modules.common import finding, module_status
from app.modules.network import resolve_records, tls_certificate
from app.modules.privacy import contains_personal_identifier, url_contains_identifier
from app.modules.validation import normalize_domain, normalize_email, normalize_phone, normalize_username, safe_public_url
from app.security import decrypt_secret

USER_AGENT = "OpenScope/0.1 (+public-source research; contact administrator)"
ADDRESS_LIKE_TITLE = (
    re.compile(r"\b\d{1,6}\s+(?:[A-Za-z0-9.'-]+\s+){0,5}(?:street|st\.?|avenue|ave\.?|road|rd\.?|boulevard|blvd\.?|lane|ln\.?|drive|dr\.?|court|ct\.?)\b", re.IGNORECASE),
    re.compile(r"\b(?:ул\.?|улица|пр-т|проспект|переулок|пер\.?)\s+[А-ЯЁа-яё0-9 .'-]{2,80},?\s+\d{1,4}\b", re.IGNORECASE),
)
USERNAME_SITES = {
    "GitHub": "https://github.com/{name}",
    "GitLab": "https://gitlab.com/{name}",
    "Codeberg": "https://codeberg.org/{name}",
    "Reddit": "https://www.reddit.com/user/{name}/",
    "Twitch": "https://www.twitch.tv/{name}",
    "Pinterest": "https://www.pinterest.com/{name}/",
    "Medium": "https://medium.com/@{name}",
    "Instagram": "https://www.instagram.com/{name}/",
    "TikTok": "https://www.tiktok.com/@{name}",
    "X": "https://x.com/{name}",
    "YouTube": "https://www.youtube.com/@{name}",
}


def public_title_is_safe(value: str) -> bool:
    """Avoid surfacing likely residential street addresses from web result titles."""
    return not any(pattern.search(value) for pattern in ADDRESS_LIKE_TITLE)


def integration_secret(db: Session, provider: str) -> tuple[bool, str]:
    settings = get_settings()
    env_values = {
        "brave": settings.brave_search_api_key,
        "hibp": settings.hibp_api_key,
        "tineye": settings.tineye_api_key,
    }
    item = db.query(Integration).filter(Integration.provider == provider).first()
    if item and not item.enabled:
        return False, ""
    if item:
        try:
            value = json.loads(decrypt_secret(item.encrypted_config)).get("secret", "")
            if value:
                return True, value
        except Exception:
            return False, ""
    return True, env_values.get(provider, "")


async def _brave_search(db: Session, query: str, count: int = 8) -> tuple[list[dict], str | None]:
    enabled, key = integration_secret(db, "brave")
    if not enabled:
        return [], "Brave Search is disabled in Sources & Integrations"
    if not key:
        return [], "Add a Brave Search API key in Sources & Integrations to enable web search"
    async with httpx.AsyncClient(timeout=12, trust_env=False, headers={"X-Subscription-Token": key, "Accept": "application/json", "User-Agent": USER_AGENT}) as client:
        response = await client.get("https://api.search.brave.com/res/v1/web/search", params={"q": query, "count": min(count, 20), "country": "ALL"})
        response.raise_for_status()
        payload = response.json()
    results = payload.get("web", {}).get("results", [])
    return results, None


async def username_search(db: Session, target: str, *, social_only: bool = False) -> list[dict]:
    username = normalize_username(target)
    social_sites = {"Reddit", "Twitch", "Pinterest", "Medium", "Instagram", "TikTok", "X", "YouTube"}
    sites = USERNAME_SITES if not social_only else {k: v for k, v in USERNAME_SITES.items() if k in social_sites}

    async def inspect(client: httpx.AsyncClient, site: str, template: str) -> dict | None:
        profile = template.format(name=quote(username, safe=""))
        try:
            response = await client.get(profile, follow_redirects=False)
            if response.status_code == 404:
                return None
            if response.status_code in {401, 403, 429}:
                return module_status("social" if social_only else "username", "limited", f"{site} did not allow an automated public check", source=profile)
            if response.status_code >= 500:
                return module_status("social" if social_only else "username", "unavailable", f"{site} returned HTTP {response.status_code}", source=profile)
            if response.status_code in {200, 301, 302, 307, 308}:
                return finding(source=site, url=profile, title=f"Possible public {site} profile", confidence=0.62,
                               evidence={"http_status": response.status_code, "verification": "HTTP profile page response; confirm manually"})
            return None
        except httpx.HTTPError as exc:
            return module_status("social" if social_only else "username", "unavailable", f"{site} request failed: {type(exc).__name__}", source=profile)

    async with httpx.AsyncClient(timeout=8, trust_env=False, headers={"User-Agent": USER_AGENT}) as client:
        items = await asyncio.gather(*(inspect(client, site, url) for site, url in sites.items()))
    output = [item for item in items if item]
    if not output:
        return [module_status("social" if social_only else "username", "complete", "No public profile page was confirmed by the checked sources")]
    return output


async def domain_search(db: Session, target: str) -> list[dict]:
    host = normalize_domain(target)
    results = []
    dns_data = await resolve_records(host)
    results.append(finding(source="DNS", url=f"https://dns.google/resolve?name={quote(host)}", title=f"DNS records for {host}", confidence=0.98, evidence=dns_data))
    addresses = dns_data.get("A", []) + dns_data.get("AAAA", [])
    public_addresses = []
    private_addresses = []
    for value in addresses:
        try:
            parsed_ip = ipaddress.ip_address(value)
            (public_addresses if parsed_ip.is_global else private_addresses).append(value)
        except ValueError:
            continue
    if private_addresses:
        results.append(module_status("domain", "limited", "TLS connection skipped because DNS returned a private or reserved address", source=f"https://{host}/"))
    elif public_addresses:
        try:
            cert = await asyncio.to_thread(tls_certificate, host)
            results.append(finding(source="TLS certificate", url=f"https://{host}/", title="Public TLS certificate details", confidence=0.99, evidence=cert))
        except Exception as exc:
            results.append(module_status("domain", "unavailable", f"TLS certificate could not be read: {type(exc).__name__}", source=f"https://{host}/"))
    else:
        results.append(module_status("domain", "unavailable", "TLS connection skipped because no public A/AAAA address was confirmed", source=f"https://{host}/"))
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=False, headers={"Accept": "application/rdap+json, application/json", "User-Agent": USER_AGENT}) as client:
            response = await client.get(f"https://rdap.org/domain/{quote(host, safe='.-')}", follow_redirects=True)
            if response.status_code == 200:
                data = response.json()
                events = [{"action": x.get("eventAction"), "date": x.get("eventDate")} for x in data.get("events", []) if x.get("eventAction") in {"registration", "expiration", "last changed"}]
                results.append(finding(source="RDAP", url=f"https://rdap.org/domain/{quote(host, safe='.-')}", title=f"Registration data for {host}", confidence=0.96,
                                       evidence={"ldh_name": data.get("ldhName"), "status": data.get("status", []), "events": events,
                                                 "nameservers": [n.get("ldhName") for n in data.get("nameservers", []) if n.get("ldhName")] }))
            else:
                results.append(module_status("domain", "unavailable", f"RDAP returned HTTP {response.status_code}", source=f"https://rdap.org/domain/{host}"))
    except (httpx.HTTPError, ValueError) as exc:
        results.append(module_status("domain", "unavailable", f"RDAP lookup failed: {type(exc).__name__}", source=f"https://rdap.org/domain/{host}"))
    return results


async def website_search(db: Session, target: str, *, metadata_only: bool = False) -> list[dict]:
    url = safe_public_url(target if "://" in target else f"https://{target}")
    async with httpx.AsyncClient(timeout=12, follow_redirects=False, trust_env=False, headers={"User-Agent": USER_AGENT}) as client:
        response = await client.get(url)
        if response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("location")
            if location:
                url = safe_public_url(urljoin(url, location))
                response = await client.get(url)
        response.raise_for_status()
        body = response.text[:1_000_000]
        headers = {key: response.headers.get(key) for key in ("server", "content-type", "strict-transport-security", "content-security-policy", "x-frame-options", "x-content-type-options", "referrer-policy") if response.headers.get(key)}
    title_match = re.search(r"<title[^>]*>(.*?)</title\s*>", body, re.IGNORECASE | re.DOTALL)
    json_ld = re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', body, re.I | re.S)
    structured_types = []
    for raw in json_ld[:5]:
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                if isinstance(obj.get("@type"), str):
                    structured_types.append(obj["@type"][:80])
        except json.JSONDecodeError:
            continue
    page_host = httpx.URL(str(response.url)).host
    evidence = {"status_code": response.status_code, "final_url": str(response.url), "headers": headers,
                "has_html_title": bool(title_match), "structured_data_types": structured_types[:20]}
    results = [finding(source="Public website", url=str(response.url), title=f"Public HTTPS page on {page_host}", confidence=0.91, evidence=evidence)]
    if not metadata_only:
        enabled, _ = integration_secret(db, "playwright")
        if not enabled:
            results.append(module_status("website", "disabled", "Playwright browser integration is disabled", source=str(response.url)))
            return results
        try:
            from app.modules.browser import capture_public_page
            capture = await capture_public_page(str(response.url))
            results.append(finding(source="Playwright", url=str(response.url), title="Browser-rendered public page", confidence=0.78, evidence=capture))
        except Exception as exc:
            results.append(module_status("website", "limited", f"Browser capture unavailable: {type(exc).__name__}", source=str(response.url)))
    return results


async def _hibp_check(db: Session, target: str) -> list[dict]:
    email = normalize_email(target)
    enabled, key = integration_secret(db, "hibp")
    if not enabled:
        return [module_status("email_exposure", "disabled", "HIBP integration is disabled")]
    if not key:
        return [module_status("email_exposure", "not_configured", "Connect a Have I Been Pwned API key in Sources & Integrations")]
    endpoint = f"https://haveibeenpwned.com/api/v3/breachedaccount/{quote(email, safe='')}"
    headers = {"hibp-api-key": key, "user-agent": USER_AGENT, "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=15, trust_env=False, headers=headers) as client:
        response = await client.get(endpoint, params={"truncateResponse": "false"})
    if response.status_code == 404:
        return [finding(source="Have I Been Pwned", url="https://haveibeenpwned.com/", title="No matching public breach notification in this source", confidence=0.92,
                        evidence={"checked": "account breach notifications", "data_classes": "not returned"})]
    response.raise_for_status()
    output = []
    for breach in response.json():
        name = breach.get("Name", "Unknown service")
        source = "https://haveibeenpwned.com/"
        output.append(finding(source="Have I Been Pwned", url=source, title=f"Listed in notification: {name}", confidence=0.9,
                              evidence={"breach_name": name, "breach_title": breach.get("Title"), "breach_date": breach.get("BreachDate"),
                                        "added_date": breach.get("AddedDate"), "data_classes": breach.get("DataClasses", []), "verified": breach.get("IsVerified")}))
    return output or [module_status("email_exposure", "complete", "No matching breach notification was returned")]


async def _web_mentions(db: Session, target: str, module: str) -> list[dict]:
    rows, issue = await _brave_search(db, f'"{target}"', count=10)
    if issue:
        return [module_status(module, "not_configured", issue)]
    identifier_query = contains_personal_identifier(target)
    output = []
    for index, item in enumerate(rows[:10]):
        url = item.get("url", "https://search.brave.com/")
        if not url.startswith("https://") or url_contains_identifier(target, url):
            continue
        title = "Public result for an authorized identifier" if identifier_query else item.get("title", "Public web result")
        if public_title_is_safe(title):
            output.append(finding(source="Brave Search", url=url, title=title, confidence=0.67,
                                  evidence={"provider_rank": index + 1}))
    return output


async def phone_directory_search(db: Session, target: str) -> list[dict]:
    phone = normalize_phone(target)
    rows, issue = await _brave_search(db, f'"{phone}" company contact', count=8)
    if issue:
        return [module_status("phone_directory", "not_configured", issue)]
    results = []
    for index, item in enumerate(rows[:8]):
        url = item.get("url", "")
        if url.startswith("https://") and not url_contains_identifier(phone, url):
            results.append(finding(source="Brave Search", url=url, title="Public organization contact page", confidence=0.58,
                                   evidence={"match_type": "public web search; association is unverified", "provider_rank": index + 1}))
    return results or [module_status("phone_directory", "complete", "No public organization directory result was returned")]


async def company_search(db: Session, target: str) -> list[dict]:
    query = target.strip()
    if "." in query and " " not in query:
        records = await domain_search(db, query)
        rows, issue = await _brave_search(db, f'"{query}" company', count=8)
    else:
        records = []
        rows, issue = await _brave_search(db, f'"{query}" company organization', count=8)
    if issue:
        records.append(module_status("company", "not_configured", issue))
        return records
    records.extend(finding(source="Brave Search", url=item.get("url", "https://search.brave.com/"), title=item.get("title", "Public organization result"), confidence=0.62,
                           evidence={"provider_rank": i + 1})
                   for i, item in enumerate(rows[:8]) if item.get("url", "").startswith("https://") and public_title_is_safe(item.get("title", "")))
    return records


async def image_reverse_search(db: Session, target: str) -> list[dict]:
    image_url = safe_public_url(target)
    enabled, key = integration_secret(db, "tineye")
    if not enabled:
        return [module_status("image_reverse", "disabled", "TinEye integration is disabled")]
    if not key:
        return [module_status("image_reverse", "not_configured", "Connect a TinEye API key in Sources & Integrations")]
    from pytineye import TinEyeAPIRequest
    api = TinEyeAPIRequest(api_url="https://api.tineye.com/rest/", api_key=key)
    response = await asyncio.to_thread(api.search_url, url=image_url, limit=20)
    output = []
    for match in response.matches:
        backlinks = [{"url": link.url, "page": link.backlink, "crawl_date": link.crawl_date.isoformat() if link.crawl_date else None} for link in (match.backlinks or [])[:10]]
        output.append(finding(source="TinEye", url=(backlinks[0]["page"] if backlinks and backlinks[0]["page"] else match.image_url),
                              title=f"Image match on {match.domain or 'public web'}", confidence=min(0.99, max(0.5, float(match.score or 50) / 100),),
                              evidence={"match_score": match.score, "image_url": match.image_url, "domain": match.domain, "backlinks": backlinks}))
    return output or [module_status("image_reverse", "complete", "No matches were returned by TinEye")]


async def run_module(db: Session, module: str, target: str) -> list[dict]:
    if module == "username":
        return await username_search(db, target)
    if module == "social":
        return await username_search(db, target, social_only=True)
    if module == "domain":
        return await domain_search(db, target)
    if module == "website":
        return await website_search(db, target)
    if module in {"email_exposure", "breach_notification"}:
        return await _hibp_check(db, target)
    if module == "phone_directory":
        return await phone_directory_search(db, target)
    if module == "company":
        return await company_search(db, target)
    if module == "web_mentions":
        return await _web_mentions(db, target, module)
    if module == "metadata":
        return await website_search(db, target, metadata_only=True)
    if module == "image_reverse":
        return await image_reverse_search(db, target)
    raise ValueError(f"Unknown module: {module}")

