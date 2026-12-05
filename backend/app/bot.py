"""Telegram UI client. Bot tokens are read from environment and never sent to clients."""
import io
import logging
import os
from uuid import UUID

import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from app.config import get_settings

settings = get_settings()
API_BASE = os.getenv("API_BASE_URL", settings.public_base_url).rstrip("/")
logger = logging.getLogger("openscope.bot")
MODULES = {
    "username": "Username Intelligence", "social": "Public Social Media", "domain": "Domain Intelligence",
    "website": "Website Intelligence", "email_exposure": "Email Exposure (own asset)",
    "phone_directory": "Phone Directory (own asset)", "company": "Company Intelligence",
    "breach_notification": "Breach Notifications (own asset)", "web_mentions": "Public Web Mentions",
    "metadata": "Metadata Analysis", "image_reverse": "Image Reverse Search",
}
SENSITIVE = {"email_exposure", "phone_directory", "breach_notification", "image_reverse"}


def requires_ownership_confirmation(module: str, target: str) -> bool:
    digits = sum(character.isdigit() for character in target)
    return module in SENSITIVE or "@" in target or digits >= 7


def menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔎 Start a search", callback_data="menu:search"), InlineKeyboardButton("🕘 History", callback_data="menu:history")],
        [InlineKeyboardButton("🔗 Link app account", callback_data="menu:link"), InlineKeyboardButton("📄 Help & privacy", callback_data="menu:help")],
    ])


def module_keyboard() -> InlineKeyboardMarkup:
    keys = list(MODULES)
    rows = [[InlineKeyboardButton(MODULES[key], callback_data=f"module:{key}")] for key in keys]
    rows.append([InlineKeyboardButton("↩ Main menu", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)


async def api_call(context: ContextTypes.DEFAULT_TYPE, method: str, path: str, *, payload: dict | None = None, internal: bool = False) -> httpx.Response:
    token = settings.internal_api_token if internal else context.user_data.get("access_token", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
        response = await client.request(method, f"{API_BASE}{path}", headers=headers, json=payload)
        if response.status_code == 401 and not internal:
            context.user_data.pop("access_token", None)
            await ensure_session_from_context(context)
            return await api_call(context, method, path, payload=payload, internal=False)
        response.raise_for_status()
        return response


async def ensure_session_from_context(context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = context.user_data.get("telegram_user_id")
    if not user_id:
        raise RuntimeError("Start the bot again to refresh the session")
    result = await api_call(context, "POST", "/api/v1/internal/telegram/users/resolve", internal=True,
                            payload={"telegram_user_id": user_id, "display_name": context.user_data.get("display_name", "Telegram user")})
    context.user_data["access_token"] = result.json()["access_token"]


async def ensure_session(update: Update, context: ContextTypes.DEFAULT_TYPE) -> str:
    if context.user_data.get("access_token"):
        return context.user_data["access_token"]
    user = update.effective_user
    if user is None:
        raise RuntimeError("Telegram user is unavailable")
    context.user_data["telegram_user_id"] = user.id
    context.user_data["display_name"] = user.full_name[:120]
    result = await api_call(context, "POST", "/api/v1/internal/telegram/users/resolve", internal=True,
                            payload={"telegram_user_id": user.id, "display_name": user.full_name[:120]})
    context.user_data["access_token"] = result.json()["access_token"]
    return context.user_data["access_token"]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat and update.effective_chat.type != "private":
        await update.effective_message.reply_text("For privacy, use OpenScope in a private chat with the bot.")
        return
    await ensure_session(update, context)
    await update.effective_message.reply_text(
        "OpenScope · Public-source intelligence\n\nSearches use publicly accessible pages and official provider APIs. Results, history and reports are shared with the iOS app and web dashboard.",
        reply_markup=menu())


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if update.effective_chat and update.effective_chat.type != "private":
        await query.message.reply_text("For privacy, use OpenScope in a private chat with the bot.")
        return
    await ensure_session(update, context)
    data = query.data or ""
    if data == "menu:search":
        await query.message.reply_text("Choose a module:", reply_markup=module_keyboard())
    elif data == "menu:history":
        await history(update, context)
    elif data == "menu:help":
        await query.message.reply_text("Use public sources only. Email and phone checks require ownership or authorization confirmation. The system does not retrieve passwords, use closed databases, bypass access controls, or expose home addresses.", reply_markup=menu())
    elif data == "menu:link":
        await query.message.reply_text("In the iOS app or web dashboard, open Settings → Link Telegram account, generate a one-time code, then send /link CODE here. The code expires after 10 minutes.", reply_markup=menu())
    elif data == "menu:home":
        await query.message.reply_text("Main menu", reply_markup=menu())
    elif data.startswith("module:"):
        module = data.split(":", 1)[1]
        if module not in MODULES:
            return
        context.user_data["pending_module"] = module
        await query.message.reply_text(f"{MODULES[module]}\nSend one public target. Use /cancel to stop.")
    elif data == "search:confirm":
        await create_search(update, context)
    elif data == "search:cancel":
        context.user_data.pop("pending_search", None)
        await query.message.reply_text("Search cancelled.", reply_markup=menu())
    elif data == "account:delete":
        try:
            await api_call(context, "DELETE", "/api/v1/users/me?confirm=true")
            context.user_data.clear()
            await query.message.reply_text("Your account and server-side history were deleted.")
        except httpx.HTTPError as exc:
            logger.warning("Telegram account deletion failed error_type=%s", type(exc).__name__)
            await query.message.reply_text("Account deletion could not be completed right now. Try again later.")


async def receive_target(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat and update.effective_chat.type != "private":
        await update.effective_message.reply_text("For privacy, use OpenScope in a private chat with the bot.")
        return
    module = context.user_data.get("pending_module")
    if not module:
        await update.effective_message.reply_text("Open the menu and choose a search module first.", reply_markup=menu())
        return
    target = (update.effective_message.text or "").strip()
    if not target:
        await update.effective_message.reply_text("Send a non-empty target or use /cancel.")
        return
    if requires_ownership_confirmation(module, target):
        context.user_data["pending_search"] = {"module": module, "target": target, "authorized_asset": True}
        await update.effective_message.reply_text(
            "Confirm that this email, phone, or image is yours, or that you have explicit authorization to assess it. The target is sent only to the configured provider and encrypted while queued.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("I confirm · Run", callback_data="search:confirm"), InlineKeyboardButton("Cancel", callback_data="search:cancel")]]))
        return
    context.user_data["pending_search"] = {"module": module, "target": target}
    await create_search(update, context)


async def create_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    pending = context.user_data.pop("pending_search", None)
    context.user_data.pop("pending_module", None)
    if not pending:
        return
    try:
        response = await api_call(context, "POST", "/api/v1/searches", payload={
            "module": pending["module"], "target": pending["target"], "authorized_asset": pending.get("authorized_asset", pending["module"] in SENSITIVE),
        })
        record = response.json()
    except httpx.HTTPStatusError as exc:
        message = "Search could not be queued. Check the input and integration settings."
        try:
            message = exc.response.json().get("detail", message)
        except Exception:
            pass
        await update.effective_message.reply_text(message, reply_markup=menu())
        return
    except httpx.HTTPError as exc:
        logger.warning("Telegram search request failed error_type=%s", type(exc).__name__)
        await update.effective_message.reply_text("Backend is temporarily unavailable. Please try again.", reply_markup=menu())
        return
    label = record.get("target_label", "[authorized asset]")
    await update.effective_message.reply_text(f"Search queued: {MODULES.get(pending['module'], pending['module'])} · {label}\nThe bot will notify you when the result is ready.", reply_markup=menu())


async def history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat and update.effective_chat.type != "private":
        await update.effective_message.reply_text("For privacy, use OpenScope in a private chat with the bot.")
        return
    await ensure_session(update, context)
    try:
        response = await api_call(context, "GET", "/api/v1/searches?limit=10")
        rows = response.json()
    except Exception as exc:
        logger.warning("Telegram history load failed error_type=%s", type(exc).__name__)
        await update.effective_message.reply_text("History is temporarily unavailable.")
        return
    if not rows:
        await update.effective_message.reply_text("No searches yet.", reply_markup=menu())
        return
    lines = ["Recent searches:"]
    for row in rows:
        lines.append(f"• {MODULES.get(row['module'], row['module'])} · {row['target_label']} · {row['status']} · {row['id']}")
    await update.effective_message.reply_text("\n".join(lines)[:3900], reply_markup=menu())


async def report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat and update.effective_chat.type != "private":
        await update.effective_message.reply_text("For privacy, use OpenScope in a private chat with the bot.")
        return
    await ensure_session(update, context)
    if len(context.args) != 2 or context.args[1].lower() not in {"pdf", "json"}:
        await update.effective_message.reply_text("Usage: /report <search-id> <pdf|json>")
        return
    try:
        search_id = UUID(context.args[0])
        response = await api_call(context, "GET", f"/api/v1/searches/{search_id}/report.{context.args[1].lower()}")
        filename = f"openscope-{search_id}.{context.args[1].lower()}"
        await update.effective_message.reply_document(document=io.BytesIO(response.content), filename=filename)
    except Exception as exc:
        logger.warning("Telegram report export failed error_type=%s", type(exc).__name__)
        await update.effective_message.reply_text("Report unavailable. Confirm its ID in /history and try again.")


async def delete_account(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat and update.effective_chat.type != "private":
        await update.effective_message.reply_text("For privacy, use OpenScope in a private chat with the bot.")
        return
    await ensure_session(update, context)
    await update.effective_message.reply_text("This permanently removes your account, history and reports. Confirm deletion?", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Delete my account", callback_data="account:delete"), InlineKeyboardButton("Cancel", callback_data="menu:home")]]))


async def link_account(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat and update.effective_chat.type != "private":
        await update.effective_message.reply_text("For privacy, use OpenScope in a private chat with the bot.")
        return
    if len(context.args) != 1:
        await update.effective_message.reply_text("Generate a one-time code in the app or dashboard Settings, then send /link CODE here. The code expires in 10 minutes.")
        return
    await ensure_session(update, context)
    user = update.effective_user
    try:
        await api_call(context, "POST", "/api/v1/internal/telegram/link/claim", internal=True,
                       payload={"telegram_user_id": user.id, "display_name": user.full_name[:120], "code": context.args[0]})
        context.user_data.pop("access_token", None)
        await ensure_session_from_context(context)
        await update.effective_message.reply_text("Telegram is linked to your OpenScope account. Existing Telegram search history has been merged and new results now sync to your app.", reply_markup=menu())
    except httpx.HTTPStatusError as exc:
        try:
            detail = exc.response.json().get("detail", "The code could not be used.")
        except Exception:
            detail = "The code could not be used."
        await update.effective_message.reply_text(detail)
    except Exception as exc:
        logger.warning("Telegram account linking failed error_type=%s", type(exc).__name__)
        await update.effective_message.reply_text("Account linking is temporarily unavailable. Try again later.")


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("pending_module", None)
    context.user_data.pop("pending_search", None)
    await update.effective_message.reply_text("Cancelled.", reply_markup=menu())


def main() -> None:
    if not settings.telegram_bot_token:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN in the environment before starting the bot")
    application = Application.builder().token(settings.telegram_bot_token).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("history", history))
    application.add_handler(CommandHandler("report", report))
    application.add_handler(CommandHandler("delete_my_account", delete_account))
    application.add_handler(CommandHandler("link", link_account))
    application.add_handler(CommandHandler("cancel", cancel))
    application.add_handler(CallbackQueryHandler(callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, receive_target))
    application.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    main()

