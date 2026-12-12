import asyncio
import logging
import time
from datetime import datetime
from aiogram import Bot
from src.config import ADMIN_IDS, get_kz_now
from src.database import get_all_user_ids

logger = logging.getLogger(__name__)

# Состояние портала ToU в памяти, чтобы избежать спама админу при каждом сбое
_portal_down_reported: bool = False
_consecutive_failures: int = 0
_consecutive_successes: int = 0
_last_alert_ts: float = 0.0
_FAILURES_THRESHOLD: int = 3
_RECOVERY_THRESHOLD: int = 2
_ALERT_COOLDOWN_SEC: float = 180.0
_portal_status: dict = {
    "is_down": False,
    "reason": "",
    "down_since": "",
}
_bot_instance: Bot | None = None


def set_bot_instance(bot: Bot | None) -> None:
    """Сохраняет экземпляр Bot для фоновых уведомлений из веб-админки."""
    global _bot_instance
    _bot_instance = bot


def get_bot_instance() -> Bot | None:
    """Возвращает сохранённый экземпляр Bot."""
    return _bot_instance


async def broadcast_maintenance_notice(enabled: bool) -> None:
    """Однократно уведомляет обычных пользователей о начале или завершении техработ."""
    bot = _bot_instance
    if not bot:
        return

    text = (
        "🔧 <b>Проводятся технические работы</b>\n\n"
        "Сейчас бот временно недоступен — мы устанавливаем обновления. "
        "Пожалуйста, попробуйте чуть позже."
        if enabled
        else "🚀 <b>Бот снова доступен!</b>\n\n"
        "Технические работы завершены, все функции работают в штатном режиме.\n\n"
        "Нажмите /start, чтобы открыть главное меню ✨"
    )

    user_ids = [uid for uid in await get_all_user_ids() if uid not in ADMIN_IDS]
    sent = 0
    for uid in user_ids:
        try:
            await bot.send_message(chat_id=uid, text=text, parse_mode="HTML")
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass

    state_word = "включён" if enabled else "выключен"
    await notify_admins(
        bot,
        f"{'🔧' if enabled else '🚀'} <b>Режим техработ {state_word}.</b>\n"
        f"Уведомление отправлено <b>{sent}</b> из <b>{len(user_ids)}</b> пользователей.",
    )


def set_portal_status(is_down: bool, reason: str = "") -> None:
    """Обновляет глобальный статус доступности портала ToU."""
    now_str = get_kz_now().strftime("%d.%m.%Y в %H:%M")
    if is_down:
        if not _portal_status["is_down"]:
            _portal_status["down_since"] = now_str
        _portal_status["is_down"] = True
        if reason:
            _portal_status["reason"] = reason
    else:
        _portal_status["is_down"] = False
        _portal_status["reason"] = ""
        _portal_status["down_since"] = ""


def get_portal_status() -> dict:
    """Возвращает текущий статус доступности портала ToU."""
    return dict(_portal_status)


async def notify_admins(bot: Bot, text: str) -> None:
    """Безопасно рассылает служебное сообщение всем администраторам."""
    if not ADMIN_IDS:
        return

    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(chat_id=admin_id, text=text, parse_mode="HTML")
        except Exception as e:
            logger.warning(f"Не удалось отправить уведомление админу {admin_id}: {e}")


async def notify_admin_startup(bot: Bot, user_count: int) -> None:
    """Уведомление администраторам о запуске бота."""
    now_str = get_kz_now().strftime("%d.%m.%Y в %H:%M:%S")
    text = (
        "🟢 <b>ToU Bot успешно запущен!</b>\n\n"
        f"🕒 Время запуска: <code>{now_str}</code>\n"
        f"⚡ СУБД: <b>SQLite (aiosqlite, Async)</b>\n"
        f"👥 Зарегистрировано студентов: <b>{user_count}</b>\n"
        "🚀 Система мониторинга и планировщик активны."
    )
    await notify_admins(bot, text)


async def notify_admin_shutdown(bot: Bot) -> None:
    """Уведомление администраторам об остановке бота."""
    now_str = get_kz_now().strftime("%d.%m.%Y в %H:%M:%S")
    text = (
        "🔴 <b>ToU Bot останавливается...</b>\n\n"
        f"🕒 Время остановки: <code>{now_str}</code>\n"
        "💤 Все сессии корректно закрыты."
    )
    await notify_admins(bot, text)


async def notify_portal_incident(bot: Bot | None, is_down: bool, reason: str = "") -> None:
    """
    Отправляет админам алерт о падении или восстановлении портала ToU.
    Использует порог подряд идущих ошибок и cooldown, чтобы исключить спам при кратковременных тормозах.
    """
    global _portal_down_reported, _consecutive_failures, _consecutive_successes, _last_alert_ts
    now_ts = time.monotonic()
    now_str = get_kz_now().strftime("%d.%m.%Y в %H:%M")

    if is_down:
        _consecutive_successes = 0
        _consecutive_failures += 1
        if _consecutive_failures < _FAILURES_THRESHOLD:
            return
        set_portal_status(True, reason)
        if not bot or _portal_down_reported:
            return
        if _last_alert_ts > 0 and (now_ts - _last_alert_ts) < _ALERT_COOLDOWN_SEC:
            return
        _portal_down_reported = True
        _last_alert_ts = now_ts
        text = (
            "🚨 <b>Алерт: Портал ToU недоступен!</b>\n\n"
            f"🕒 Время: <code>{now_str}</code>\n"
            f"⚠️ Причина: <code>{reason or 'Сервер ToU не отвечает'}</code>\n\n"
            "ℹ️ <i>Студенты автоматически переводятся на резервный оффлайн-кэш.</i>"
        )
        await notify_admins(bot, text)

    else:
        _consecutive_failures = 0
        _consecutive_successes += 1
        if _portal_down_reported and _consecutive_successes < _RECOVERY_THRESHOLD:
            return
        set_portal_status(False)
        if not bot or not _portal_down_reported:
            return
        _portal_down_reported = False
        _last_alert_ts = now_ts
        text = (
            "✅ <b>Портал ToU снова в сети!</b>\n\n"
            f"🕒 Время: <code>{now_str}</code>\n"
            "🎉 Связь с сайтом университета полностью восстановлена."
        )
        await notify_admins(bot, text)


async def notify_admin_error(bot: Bot, error: Exception, context_info: str = "") -> None:
    """Отправляет администраторам уведомление о критической ошибке или сбое хендлера."""
    now_str = get_kz_now().strftime("%d.%m.%Y в %H:%M:%S")
    error_type = type(error).__name__
    error_msg = str(error)[:300]

    text = (
        "🚨 <b>Исключение в работе бота!</b>\n\n"
        f"🕒 Время: <code>{now_str}</code>\n"
        f"📌 Контекст: <code>{context_info or 'Global Error'}</code>\n"
        f"⚠️ Ошибка: <b>{error_type}</b>\n"
        f"<code>{error_msg}</code>"
    )
    await notify_admins(bot, text)
