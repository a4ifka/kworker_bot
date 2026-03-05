import asyncio
import html
import logging
import os
import re
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from dotenv import load_dotenv
from kwork import Kwork

load_dotenv()

BOT_TOKEN: str = os.environ["BOT_TOKEN"]
ADMIN_ID: int = int(os.environ["ADMIN_ID"])
KWORK_LOGIN: str = os.environ["KWORK_LOGIN"]
KWORK_PASSWORD: str = os.environ["KWORK_PASSWORD"]
KWORK_CATEGORY_IDS: list[int] = [
    int(x.strip())
    for x in os.environ.get("KWORK_CATEGORY_IDS", "").split(",")
    if x.strip()
]
PROXY: str | None = os.environ.get("PROXY_URL")
ORDERS_INTERVAL: int = int(os.environ.get("ORDERS_INTERVAL", "300"))
MESSAGES_INTERVAL: int = int(os.environ.get("MESSAGES_INTERVAL", "60"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

seen_order_ids: set[int] = set()
seen_dialogs: dict[int, str] = {}  # user_id -> последний текст сообщения


def clean(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()


def kwork_client() -> Kwork:
    return Kwork(login=KWORK_LOGIN, password=KWORK_PASSWORD, proxy=PROXY)


# ─── Автопарсинг новых заказов ────────────────────────────────────────────────

async def poll_orders() -> None:
    global seen_order_ids
    try:
        async with kwork_client() as api:
            projects = await api.get_projects(categories_ids=KWORK_CATEGORY_IDS)
        seen_order_ids = {p.id for p in projects if p.id}
        log.info("Заказы: инициализировано %d в памяти", len(seen_order_ids))
    except Exception as e:
        log.error("Заказы: ошибка инициализации: %s", e)

    while True:
        await asyncio.sleep(ORDERS_INTERVAL)
        try:
            async with kwork_client() as api:
                projects = await api.get_projects(categories_ids=KWORK_CATEGORY_IDS)
            for project in projects:
                if not project.id or project.id in seen_order_ids:
                    continue
                seen_order_ids.add(project.id)
                description = clean(project.description or project.title or "—")
                if len(description) > 300:
                    description = description[:300] + "…"
                text = (
                    f"🆕 <b>Новый заказ!</b>\n\n"
                    f"👤 <b>Заказчик:</b> {html.escape(project.username or '—')}\n"
                    f"📄 <b>Описание:</b> {description}\n"
                    f"💰 <b>Цена:</b> {project.price or '—'} ₽"
                )
                kb = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(
                        text="🔗 Открыть заказ",
                        url=f"https://kwork.ru/projects/{project.id}/view",
                    )
                ]])
                await bot.send_message(ADMIN_ID, text, reply_markup=kb, parse_mode="HTML")
        except Exception as e:
            log.error("Заказы: ошибка проверки: %s", e)


# ─── Мониторинг входящих сообщений ───────────────────────────────────────────

async def poll_messages() -> None:
    global seen_dialogs
    try:
        async with kwork_client() as api:
            dialogs = await api.get_dialogs_page()
        for d in (dialogs or []):
            uid = getattr(d, "user_id", None) or getattr(d, "id", None)
            body = str(getattr(d, "body", None) or getattr(d, "text", None) or "")
            if uid:
                seen_dialogs[uid] = body
        log.info("Сообщения: инициализировано %d диалогов", len(seen_dialogs))
    except Exception as e:
        log.error("Сообщения: ошибка инициализации: %s", e)

    while True:
        await asyncio.sleep(MESSAGES_INTERVAL)
        try:
            async with kwork_client() as api:
                dialogs = await api.get_dialogs_page()
            for d in (dialogs or []):
                uid = getattr(d, "user_id", None) or getattr(d, "id", None)
                if uid is None:
                    continue
                username = getattr(d, "username", None) or "—"
                body = str(getattr(d, "body", None) or getattr(d, "text", None) or "")
                prev = seen_dialogs.get(uid)
                if prev is not None and body and body != prev:
                    seen_dialogs[uid] = body
                    text_clean = clean(body)[:500]
                    notification = (
                        f"💬 <b>Новое сообщение на Kwork</b>\n\n"
                        f"👤 <b>От:</b> {html.escape(username)}\n"
                        f"📝 <b>Текст:</b> {text_clean}"
                    )
                    kb = InlineKeyboardMarkup(inline_keyboard=[[
                        InlineKeyboardButton(text="📨 Открыть чат", url="https://kwork.ru/inbox")
                    ]])
                    await bot.send_message(ADMIN_ID, notification, reply_markup=kb, parse_mode="HTML")
                elif prev is None:
                    seen_dialogs[uid] = body
        except Exception as e:
            log.error("Сообщения: ошибка проверки: %s", e)


# ─── Telegram бот ────────────────────────────────────────────────────────────

START_KB = InlineKeyboardMarkup(inline_keyboard=[[
    InlineKeyboardButton(text="🔍 Запуск вручную", callback_data="fetch_orders")
]])


@dp.message(Command("start"))
async def cmd_start(message: Message) -> None:
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer(
        f"✅ <b>Бот активен</b>\n\n"
        f"🔄 Новые заказы — каждые {ORDERS_INTERVAL // 60} мин.\n"
        f"💬 Входящие сообщения — каждые {MESSAGES_INTERVAL} сек.",
        reply_markup=START_KB,
        parse_mode="HTML",
    )


@dp.callback_query(F.data == "fetch_orders")
async def fetch_orders(callback: CallbackQuery) -> None:
    if callback.from_user.id != ADMIN_ID:
        return

    await callback.answer()
    status_msg = await callback.message.answer("⏳ Загружаю заказы...")

    try:
        async with kwork_client() as api:
            projects = await api.get_projects(categories_ids=KWORK_CATEGORY_IDS)

        await status_msg.delete()

        if not projects:
            await callback.message.answer("Заказы не найдены.")
            return

        for project in projects[:5]:
            description = clean(project.description or project.title or "—")
            if len(description) > 300:
                description = description[:300] + "…"
            text = (
                f"👤 <b>Заказчик:</b> {html.escape(project.username or '—')}\n"
                f"📄 <b>Описание:</b> {description}\n"
                f"💰 <b>Цена:</b> {project.price or '—'} ₽"
            )
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text="🔗 Открыть заказ",
                    url=f"https://kwork.ru/projects/{project.id}/view",
                )
            ]])
            await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")

    except Exception as e:
        log.error("Ошибка получения заказов: %s", e)
        try:
            await status_msg.delete()
        except Exception:
            pass
        await callback.message.answer("❌ Ошибка получения заказов")


# ─── Запуск ───────────────────────────────────────────────────────────────────

@dp.startup()
async def on_startup(*_) -> None:
    asyncio.create_task(poll_orders())
    asyncio.create_task(poll_messages())
    log.info("Фоновые задачи запущены (заказы каждые %ds, сообщения каждые %ds)",
             ORDERS_INTERVAL, MESSAGES_INTERVAL)


async def main() -> None:
    log.info("Бот запущен. ADMIN_ID=%s, категории=%s", ADMIN_ID, KWORK_CATEGORY_IDS)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
