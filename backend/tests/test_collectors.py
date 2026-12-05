from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.modules import collectors


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module,collector_name",
    [
        ("username", "username_search"),
        ("social", "username_search"),
        ("domain", "domain_search"),
        ("website", "website_search"),
        ("email_exposure", "_hibp_check"),
        ("phone_directory", "phone_directory_search"),
        ("company", "company_search"),
        ("breach_notification", "_hibp_check"),
        ("web_mentions", "_web_mentions"),
        ("metadata", "website_search"),
        ("image_reverse", "image_reverse_search"),
    ],
)
async def test_each_module_routes_to_its_collector(monkeypatch, module, collector_name):
    stub = AsyncMock(return_value=[{"title": "checked"}])
    monkeypatch.setattr(collectors, collector_name, stub)
    result = await collectors.run_module(None, module, "test-target")
    assert result == [{"title": "checked"}]
    assert stub.await_count == 1
    assert stub.await_args.args[1] == "test-target"


@pytest.mark.asyncio
async def test_missing_hibp_key_is_reported_as_not_configured(monkeypatch):
    monkeypatch.setattr(collectors, "integration_secret", lambda db, provider: (True, ""))
    result = await collectors._hibp_check(None, "person@example.org")
    assert result[0]["kind"] == "module_status"
    assert result[0]["status"] == "not_configured"


def test_public_result_titles_filter_street_addresses():
    assert not collectors.public_title_is_safe("A record at 12 Main Street")
    assert not collectors.public_title_is_safe("ул. Ленина 12, открытый справочник")
    assert collectors.public_title_is_safe("Acme launches a new public report")


@pytest.mark.asyncio
async def test_website_result_does_not_copy_page_text_or_title(monkeypatch):
    url = "https://example.org"
    response = httpx.Response(
        200,
        request=httpx.Request("GET", url),
        text="<html><head><title>123 Private Street</title></head><body>Resident address 123 Private Street</body></html>",
    )

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, *args, **kwargs):
            return response

    monkeypatch.setattr(collectors, "safe_public_url", lambda target: target)
    monkeypatch.setattr(collectors.httpx, "AsyncClient", Client)
    monkeypatch.setattr(collectors, "integration_secret", lambda db, provider: (False, ""))
    result = await collectors.website_search(None, url)
    rendered = str(result)
    assert "123 Private Street" not in rendered
    assert "Public HTTPS page on example.org" in rendered


@pytest.mark.asyncio
async def test_domain_does_not_connect_to_private_dns_address(monkeypatch):
    monkeypatch.setattr(collectors, "resolve_records", AsyncMock(return_value={"A": ["192.168.1.4"], "AAAA": [], "MX": [], "NS": [], "TXT": []}))
    tls = Mock()
    monkeypatch.setattr(collectors, "tls_certificate", tls)

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, *args, **kwargs):
            return httpx.Response(200, request=httpx.Request("GET", "https://rdap.org"), json={"events": []})

    monkeypatch.setattr(collectors.httpx, "AsyncClient", Client)
    results = await collectors.domain_search(None, "example.org")
    tls.assert_not_called()
    assert any(item.get("status") == "limited" for item in results)


@pytest.mark.asyncio
async def test_social_username_checks_cover_only_social_templates(monkeypatch):
    requested = []

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, **kwargs):
            requested.append(url)
            return httpx.Response(404, request=httpx.Request("GET", url))

    monkeypatch.setattr(collectors.httpx, "AsyncClient", Client)
    await collectors.username_search(None, "alice", social_only=True)
    assert {url.split("/")[2] for url in requested} == {
        "www.reddit.com", "www.twitch.tv", "www.pinterest.com", "medium.com",
        "www.instagram.com", "www.tiktok.com", "x.com", "www.youtube.com",
    }
    assert all("alice" in url for url in requested)


@pytest.mark.asyncio
async def test_company_search_filters_address_like_titles(monkeypatch):
    monkeypatch.setattr(collectors, "_brave_search", AsyncMock(return_value=(
        [
            {"url": "https://example.org/contact", "title": "12 Main Street · Acme"},
            {"url": "https://example.org/about", "title": "Acme public company information"},
        ], None,
    )))
    result = await collectors.company_search(None, "Acme Incorporated")
    assert len(result) == 1
    assert result[0]["title"] == "Acme public company information"


@pytest.mark.asyncio
async def test_web_mentions_masks_personal_identifier_in_result_titles(monkeypatch):
    monkeypatch.setattr(collectors, "_brave_search", AsyncMock(return_value=(
        [
            {"url": "https://example.org/search?q=alice%40example.org", "title": "Alice"},
            {"url": "https://example.org/public", "title": "alice@example.org public listing"},
        ], None,
    )))
    result = await collectors._web_mentions(None, "alice@example.org", "web_mentions")
    assert len(result) == 1
    assert result[0]["title"] == "Public result for an authorized identifier"
    assert "alice@example.org" not in str(result)


@pytest.mark.asyncio
async def test_phone_directory_uses_generic_titles(monkeypatch):
    monkeypatch.setattr(collectors, "_brave_search", AsyncMock(return_value=(
        [{"url": "https://example.org/contact", "title": "+1 202 555 0179 · Call the owner"}], None,
    )))
    result = await collectors.phone_directory_search(None, "+12025550179")
    assert result[0]["title"] == "Public organization contact page"
    assert "+1 202 555 0179" not in str(result)

