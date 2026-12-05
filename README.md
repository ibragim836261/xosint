# OpenScope OSINT Platform

OpenScope is a self-hosted public-source intelligence workspace with one API and PostgreSQL database shared by the web dashboard, Telegram bot, and native iOS app. Searches run in a Redis/RQ background queue. Every finding includes a source URL, observation time, and confidence value; provider limitations are returned as explicit module status messages.

The platform is designed for lawful public-source research. It does not search closed personal databases, retrieve passwords, bypass logins or CAPTCHAs, scan private networks, or publish home addresses. Email and phone checks require the operator to confirm ownership or authorization. HIBP returns breach notification metadata only, never passwords or raw dumps.

## Project layout

```text
backend/app/       FastAPI API, source modules, queue worker, OAuth, admin web dashboard
backend/tests/     Validation and security tests
ios/               SwiftUI app source and XcodeGen project spec
deploy/            Caddy HTTPS reverse proxy
schema.sql         PostgreSQL schema for a new database volume
.github/workflows/ Backend, container and iOS build workflows
docker-compose.yml PostgreSQL, Redis, API, worker, Telegram, backups and HTTPS proxy
```

## Requirements

- Docker Engine with Docker Compose v2 on the server.
- A DNS name that points to the server for public HTTPS deployments.
- A Telegram bot token from BotFather if the Telegram client is wanted.
- Optional API credentials: Brave Search, Have I Been Pwned, TinEye, and GitHub OAuth.
- Xcode on macOS to build/install the iOS app. A signed IPA additionally needs an Apple distribution certificate and provisioning profile.

## Quick start (local development)

1. Copy `.env.example` to `.env` and replace `JWT_SECRET_KEY`, `INTERNAL_API_TOKEN`, and `ADMIN_PASSWORD` with unique values. Generate a Fernet key for `DATA_ENCRYPTION_KEY` with Python:

   ```powershell
   python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
   ```

2. Set `APP_ENV=development`, keep `PUBLIC_BASE_URL=http://localhost:8000`, then start the API stack:

   ```powershell
   docker compose up -d --build
   ```

3. Open [http://localhost:8000](http://localhost:8000), create a user account, and sign in. The admin account is created only when `ADMIN_EMAIL` and `ADMIN_PASSWORD` are set at first startup. Set these before the first run.

4. Enable integrations in **Sources & Integrations**. An administrator can enter shared provider keys there; the database stores them encrypted. Alternatively, set the corresponding environment variable and restart services.

5. To start the Telegram bot, add `TELEGRAM_BOT_TOKEN` to `.env` and run:

   ```powershell
   docker compose --profile telegram up -d --build
   ```

6. To schedule daily database backups, run:

   ```powershell
   docker compose --profile backup up -d
   ```

Backups are written to `./backups`. Store a separate encrypted copy off the host and periodically verify restore procedures.

## Production HTTPS deployment

1. Set `APP_ENV=production`, a strong unique `JWT_SECRET_KEY`, a separate strong `INTERNAL_API_TOKEN`, and a generated `DATA_ENCRYPTION_KEY` in `.env`.
2. Set `PUBLIC_DOMAIN=osint.example.com`, `PUBLIC_BASE_URL=https://osint.example.com`, and `CORS_ORIGINS=["https://osint.example.com"]`. Point DNS to the server and allow inbound TCP 80/443 (and UDP 443 if desired).
3. Set `POSTGRES_PASSWORD` to a strong random value and match it in the `.env` database URL if running outside Compose. Compose supplies the service-to-service database URL internally.
4. Start production services:

   ```powershell
   docker compose --profile production --profile telegram --profile backup up -d --build
   ```

5. Keep ports 8000, 5432, and 6379 private. Compose binds the API port to loopback; Caddy terminates TLS and obtains certificates for `PUBLIC_DOMAIN`.
6. Back up `.env` key material separately. Losing `DATA_ENCRYPTION_KEY` makes queued targets, provider settings, and OAuth tokens unreadable. Key rotation needs a planned decrypt/re-encrypt migration.

Use a unique `DATA_ENCRYPTION_KEY` and never use the development defaults in production. PostgreSQL data and backups include user search history. Account deletion cascades through history and connected OAuth tokens.

## API and security

- API base path: `/api/v1`; interactive API reference: `/docs`.
- Registration, login and short-lived signed bearer tokens are available at `/auth/register` and `/auth/login`. Passwords use Argon2id via `pwdlib`.
- Searches and reports are scoped to the authenticated account. Admin endpoints require the `admin` role. Telegram identities are created through a separate internal route protected by `INTERNAL_API_TOKEN`.
- Redis-backed IP rate limiting, a 15-minute per-user cache for non-sensitive public searches, CORS allowlists, security response headers, HTTPS deployment, provider timeouts, and ownership confirmation are enabled. Email, phone, breach-notification, image searches, and any email/phone-like target bypass the cache.
- Email and phone targets are encrypted while queued and cleared after processing; image URLs are also encrypted and reduced to a generic history label. Linked Telegram accounts receive completion notifications for searches started by any client. Provider queries necessarily disclose the target to the selected provider; the UI identifies the relevant source.
- OAuth is server-side. The GitHub connection requests only `read:user` and `user:email`, stores its access token encrypted, and can be disconnected from Sources & Integrations.
- Delete an individual search in History. Delete the account through Settings; this removes its searches and OAuth connections.

Do not place API credentials in iOS source, build settings, URL parameters, or logs. The app stores only its bearer token in Keychain and calls the same backend as the other clients.

## Search modules and providers

| Module | Implementation | Optional provider |
|---|---|---|
| Username Intelligence | Public profile page status checks on GitHub, GitLab, Codeberg, Reddit, Twitch, Pinterest, Medium, Instagram, TikTok, X, YouTube | None |
| Public Social Media Intelligence | Public checks on supported Reddit, Twitch, Pinterest, Medium, Instagram, TikTok, X, and YouTube profile pages | None |
| Domain Intelligence | Public DNS records, TLS certificate and RDAP domain record | None |
| Website Intelligence | Public HTTPS security headers, title-presence flag, structured-data types, isolated Playwright metadata capture | Playwright Chromium bundled in container |
| Public Email Exposure Checker | Account breach notification lookup; no passwords/dumps | HIBP API key and ownership confirmation |
| Public Phone Directory Checker | Search results for organization contact pages; no address/location extraction | Brave Search API key and ownership confirmation |
| Company Intelligence | Domain records plus public organization search results | Brave Search API key for web results |
| Public Breach Notification Checker | HIBP breach notification metadata only | HIBP API key and ownership confirmation |
| Public Web Mentions | Cited links/titles and provider snippets from public web search | Brave Search API key |
| Metadata Analysis | Public page security headers, Open Graph, JSON-LD, TLS/DNS records | None |
| Image Reverse Search | Licensed reverse-image search by public HTTPS image URL | TinEye paid API key |

The username/social checks are availability signals, not proof that two profiles belong to the same person. Pages can block automated checks or return misleading status codes. The website collector does not save page body text or title contents. Search results and confidence values are leads; verify source pages manually. Providers may rate-limit, change coverage, or require paid plans.

## Sources & Integrations

The web/iOS **Sources & Integrations** section exposes provider status and enable/disable controls. Admins may add Brave, HIBP, or TinEye credentials. GitHub OAuth uses the configured `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`; register this callback URL with GitHub:

```text
https://YOUR_PUBLIC_DOMAIN/api/v1/oauth/github/callback
```

For browser automation, the container installs Playwright Chromium, Firefox and WebKit. Set `PLAYWRIGHT_ENGINE=chromium|firefox|webkit` to select the engine. Chromium can use `PLAYWRIGHT_CHANNEL=chrome|msedge` when that branded browser is installed in the runtime image. Playwright WebKit is not Safari; Safari automation is not available in this Linux server image. Do not configure browser automation to log in to a target or bypass an access control.

## Telegram commands

- `/start` — menu and search modules.
- `/history` — recent searches shared with other clients.
- `/report <search-id> pdf` or `/report <search-id> json` — download a report.
- `/delete_my_account` — request confirmation, then delete account and history.
- `/cancel` — clear the current search prompt.

The bot uses long polling and needs only `TELEGRAM_BOT_TOKEN` plus the internal backend token from `.env`. It never requires a bot token in the app or iOS build.

## iOS app

The SwiftUI app includes Dashboard, Search, Search History, Sources & Integrations, Settings, and role-gated Admin Panel sections. It uses Keychain for bearer-token storage and downloads PDF/JSON reports from the shared API.

The project is generated with XcodeGen. On macOS:

```bash
brew install xcodegen
cd ios
xcodegen generate --spec project.yml
open OpenScope.xcodeproj
```

Set the backend HTTPS URL in the sign-in screen and build for a signed device from Xcode. A local IPA cannot be built in this Windows workspace because Xcode and the iOS SDK are macOS-only.

## CI and signed IPA

GitHub Actions runs backend lint/tests/container build and an iOS Simulator build. The iOS workflow can also export a signed IPA when manually dispatched with these repository secrets:

- `IOS_P12_BASE64`, `IOS_P12_PASSWORD`
- `IOS_PROVISIONING_PROFILE_BASE64`, `IOS_TEAM_ID`, `IOS_KEYCHAIN_PASSWORD`

The provisioning profile must match bundle ID `org.openscope.ios`; update `ios/project.yml` and the workflow export profile mapping if you use another identifier. Without Apple signing credentials, CI publishes only the unsigned simulator `.app`, not an installable IPA.

## Development checks

```powershell
python -m pip install -e ".[dev]"
ruff check backend
pytest -q
docker build -t openscope:local .
```

The backend tests cover input normalization, private/local address rejection, password hashing, token issuance, and encrypted-secret round trips. Provider live requests require credentials and should be checked from the deployed server. The local Windows workspace has no Docker, Swift, or Xcode toolchain, so container startup and native iOS compilation must run locally on the target/server or through the included CI workflows.

