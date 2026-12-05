from urllib.parse import urlparse

from app.config import get_settings
from app.modules.validation import safe_public_url


async def capture_public_page(url: str) -> dict:
    """Render a public HTTPS page in an isolated Playwright context."""
    from playwright.async_api import async_playwright

    settings = get_settings()
    safe_public_url(url)
    async with async_playwright() as playwright:
        engine = getattr(playwright, settings.playwright_engine)
        launch_options = {"headless": True}
        if settings.playwright_engine == "chromium":
            launch_options["args"] = ["--disable-dev-shm-usage"]
            if settings.playwright_channel:
                launch_options["channel"] = settings.playwright_channel
        browser = await engine.launch(**launch_options)
        context = await browser.new_context(
            user_agent="OpenScope/0.1 (+public-source research)",
            java_script_enabled=True,
            accept_downloads=False,
        )

        async def restrict(route) -> None:
            request_url = route.request.url
            parsed = urlparse(request_url)
            if parsed.scheme not in {"https", "http"}:
                await route.abort()
                return
            try:
                safe_public_url(request_url)
            except ValueError:
                await route.abort()
                return
            await route.continue_()

        await context.route("**/*", restrict)
        page = await context.new_page()
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=12000)
            await page.wait_for_timeout(500)
            output = {
                "final_url": page.url,
                "status_code": response.status if response else None,
                "page_rendered": True,
            }
        finally:
            await context.close()
            await browser.close()
        return output

