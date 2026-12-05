# OpenScope — OSINT-платформа по открытым источникам

OpenScope объединяет FastAPI backend, PostgreSQL, Redis/RQ, веб-панель, Telegram-бот и нативный SwiftUI-клиент. Клиенты работают через один API и одну базу. Задания выполняются фоновой очередью, а результаты и отчёты синхронизируются между клиентами.

Redis также хранит IP-лимиты и кэш до 15 минут для несекретного публичного поиска в рамках одной учётной записи. Поиск email, телефона, уведомлений об утечках и изображений не кэшируется.

Платформа предназначена для законного анализа публичных источников. В ней нет доступа к закрытым базам, сбору паролей, обходу авторизации/CAPTCHA, сканированию частных сетей или публикации домашних адресов. Для email, телефона и обратного поиска изображения пользователь подтверждает владение активом либо разрешение на его проверку.

## Состав проекта

```text
backend/app/             API, Telegram-бот, очередь, источники и веб-панель
backend/tests/           проверки валидации, безопасности и публичных источников
ios/                     исходный код SwiftUI и спецификация XcodeGen
deploy/                  конфигурация Caddy для HTTPS
schema.sql               схема PostgreSQL для нового хранилища
docker-compose.yml       PostgreSQL, Redis, API, worker, бот, backup и Caddy
.github/workflows/       CI backend/container и сборка iOS
```

## Быстрый запуск сервера

Нужен сервер с Docker Engine и Docker Compose v2. Создайте `.env` из `.env.example` и задайте уникальные секреты:

```powershell
Copy-Item .env.example .env
python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
```

Запишите сгенерированное значение в `DATA_ENCRYPTION_KEY`; замените `JWT_SECRET_KEY`, `INTERNAL_API_TOKEN`, `POSTGRES_PASSWORD`, `ADMIN_EMAIL` и `ADMIN_PASSWORD`. Администратор создаётся при первом старте, если заданы `ADMIN_EMAIL` и `ADMIN_PASSWORD`.

Для локальной разработки оставьте `APP_ENV=development` и `PUBLIC_BASE_URL=http://localhost:8000`, затем запустите:

```powershell
docker compose up -d --build
```

Откройте [http://localhost:8000](http://localhost:8000), создайте обычную учётную запись или войдите под администратором. В **Sources & Integrations** можно хранить общие ключи Brave Search, HIBP и TinEye; они шифруются на сервере и не отправляются в iOS.

### Публичный HTTPS-сервер

Укажите домен, направьте DNS на сервер и настройте `APP_ENV=production`, `PUBLIC_DOMAIN`, `PUBLIC_BASE_URL=https://ваш-домен`, `CORS_ORIGINS=["https://ваш-домен"]`, сильные секреты и пароль PostgreSQL. Откройте входящие TCP 80/443, затем запустите:

```powershell
docker compose --profile production up -d --build
```

Порт API доступен только локально; Caddy завершает HTTPS. Не публикуйте порты PostgreSQL и Redis. Для ежедневной резервной копии добавьте профиль `backup`; файлы появятся в `./backups`. Храните отдельную зашифрованную копию вне сервера и регулярно проверяйте восстановление.

## Telegram и единая история

Создайте бота через BotFather, положите только `TELEGRAM_BOT_TOKEN` в серверный `.env`, затем запустите:

```powershell
docker compose --profile telegram up -d --build
```

Бот использует тот же API. `/start` открывает меню, `/history` показывает историю, `/report ID pdf` и `/report ID json` экспортируют результат, `/delete_my_account` удаляет учётную запись после подтверждения.

Чтобы объединить гостевую историю Telegram с аккаунтом приложения, в разделе Settings создайте одноразовый код и отправьте боту `/link КОД` в личном чате. Код действует 10 минут и используется один раз. После привязки оба клиента видят общую историю и отчёты.

## Источники и ограничения

| Раздел | Что проверяется | Настройка |
|---|---|---|
| Username Intelligence | публичные страницы GitHub, GitLab, Codeberg, Reddit, Twitch, Pinterest, Medium, Instagram, TikTok, X и YouTube | не требуется |
| Public Social Media Intelligence | публичные страницы поддерживаемых соцсетей | не требуется |
| Domain Intelligence | публичные DNS/RDAP-записи и TLS-сертификат | не требуется |
| Website Intelligence | HTTPS-заголовки безопасности, наличие title без сохранения его содержимого, типы JSON-LD; изолированный Playwright | браузерный образ включён в Docker |
| Email Exposure / Breach Notification | уведомления о компрометациях, без паролей и дампов | API-ключ HIBP; подтверждение владения/разрешения |
| Phone Directory | публичные веб-результаты страниц контактов организаций | API-ключ Brave; подтверждение владения/разрешения |
| Company Intelligence / Web Mentions | публичный веб-поиск | API-ключ Brave |
| Metadata Analysis | публичные DNS/TLS и метаданные сайта | не требуется |
| Image Reverse Search | поиск по общедоступному HTTPS URL изображения | лицензированный API-ключ TinEye; подтверждение владения/разрешения |

Статус страницы не доказывает, что профиль принадлежит искомому человеку. Достоверность — оценка источника, а не установленная идентичность. Блокировки и лимиты источников показываются отдельно. Внешний провайдер получает поисковый запрос; используйте только источники и данные, на обработку которых у вас есть право.

Модуль Playwright запускается в отдельном контексте без логина и ограничивает доступ к loopback/private/reserved адресам. `PLAYWRIGHT_ENGINE` принимает `chromium`, `firefox` или `webkit`; Chrome и Edge поддерживаются как каналы Chromium, если установлены в образ. Playwright WebKit не является Safari; управление Safari в Linux-контейнере недоступно. CAPTCHA, 2FA и ограничения сайтов не обходятся. Для поиска организаций адресоподобные заголовки результатов отбрасываются.

## OAuth и Sources & Integrations

GitHub OAuth подключается только через официальный OAuth flow и хранит зашифрованный токен на сервере. Пароль пользователя не запрашивается. Задайте `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` и callback URL:

```text
https://ВАШ-ДОМЕН/api/v1/oauth/github/callback
```

Используются разрешения `read:user` и `user:email`. Соединение можно отключить из интерфейса; backend запрашивает отзыв токена у GitHub.

Ключи API находятся только в `.env` или зашифрованной конфигурации backend. Не включайте `.env` в ZIP/репозиторий и не записывайте секреты в IPA. Для выпуска сервера обязательно задайте HTTPS и отдельные значения JWT, внутреннего токена, пароля PostgreSQL и ключа шифрования. Telegram отправляет итоговые уведомления по задачам из любого клиента, если Telegram привязан к аккаунту.

## iOS-приложение и IPA

Приложение написано на SwiftUI и содержит Dashboard, поиск, историю, отчёты, Sources & Integrations, Settings и раздел администратора для admin-пользователей. Access token хранится в Keychain. Адрес backend вводится на экране входа.

Сборка требует macOS/Xcode; спецификация XcodeGen находится в `ios/project.yml`:

```bash
brew install xcodegen
cd ios
xcodegen generate --spec project.yml
open OpenScope.xcodeproj
```

В текущем Windows-окружении нет Xcode и iOS SDK, поэтому установить приложение на устройство или сформировать подписанный IPA здесь нельзя. GitHub Actions собирает iOS Simulator `.app`; workflow может собрать IPA после настройки Apple signing secrets `IOS_P12_BASE64`, `IOS_P12_PASSWORD`, `IOS_PROVISIONING_PROFILE_BASE64`, `IOS_TEAM_ID`, `IOS_KEYCHAIN_PASSWORD` и запуска вручную.

## Проверка backend

```powershell
python -m pip install -e ".[dev]"
ruff check backend
pytest -q
```

Провайдерские live-запросы требуют настроенных API-ключей и проверки уже на развёрнутом сервере. В локальной среде также отсутствуют Docker и Xcode, поэтому полный запуск Compose и сборка iOS выполняются на целевой инфраструктуре или в GitHub Actions.

