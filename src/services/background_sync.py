"""
Фоновая синхронизация данных студентов (расписание, успеваемость, статус) с порталом ToU.
Запускается планировщиком каждые 15 минут. При падении или таймауте портала
старый кэш в SQLite НЕ перезаписывается — пользователи продолжают видеть
последние сохранённые актуальные данные.
"""
import asyncio
import json
import logging

from aiogram import Bot

from src.config import get_kz_now
from src.database import (
    get_all_user_ids,
    get_user_credentials,
    save_cached_academic_status,
    save_cached_schedule,
    save_cached_zhurnal,
)
from src.services.parser import parse_academic_status, parse_zhurnal
from src.services.tou_client import get_dashboard_html, get_schedule_html, get_zhurnal_html

_sync_lock = asyncio.Lock()


async def _refresh_single_user(user_id: int, bot: Bot) -> bool:
    """Обновляет кэш одного пользователя. Возвращает True, если хотя бы один раздел обновлён."""
    creds = await get_user_credentials(user_id)
    if not creds:
        return False

    login, password = creds
    if not password:
        # Режим Zero-Storage: пароль не сохранён на диск, фоновое обновление невозможно
        return False

    now_str = get_kz_now().strftime("%d.%m.%Y в %H:%M")

    sched_res, zhurnal_res, dash_res = await asyncio.gather(
        get_schedule_html(login, password, bot=bot),
        get_zhurnal_html(login, password, bot=bot),
        get_dashboard_html(login, password, bot=bot),
        return_exceptions=True,
    )

    updated = False

    if isinstance(sched_res, tuple) and len(sched_res) == 2 and sched_res[0] and sched_res[1]:
        await save_cached_schedule(user_id, sched_res[1], now_str)
        updated = True

    if isinstance(zhurnal_res, tuple) and len(zhurnal_res) == 2 and zhurnal_res[0] and zhurnal_res[1]:
        try:
            zhurnal_dict = parse_zhurnal(zhurnal_res[1])
            if isinstance(zhurnal_dict, dict):
                await save_cached_zhurnal(user_id, json.dumps(zhurnal_dict, ensure_ascii=False), now_str)
                updated = True
        except Exception as e:
            logging.warning(f"Фоновый парсинг журнала для {user_id} не удался: {e}")

    if isinstance(dash_res, tuple) and len(dash_res) == 2 and dash_res[0] and dash_res[1]:
        try:
            status_dict = parse_academic_status(dash_res[1])
            if isinstance(status_dict, dict):
                await save_cached_academic_status(user_id, json.dumps(status_dict, ensure_ascii=False), now_str)
                updated = True
        except Exception as e:
            logging.warning(f"Фоновый парсинг статуса для {user_id} не удался: {e}")

    return updated


async def auto_refresh_all_users_task(bot: Bot) -> None:
    """Периодически (раз в 15 минут) обновляет кэш всех пользователей в фоне."""
    if _sync_lock.locked():
        return

    async with _sync_lock:
        try:
            user_ids = await get_all_user_ids()
            if not user_ids:
                return

            refreshed = 0
            for idx, user_id in enumerate(user_ids):
                try:
                    if await _refresh_single_user(user_id, bot):
                        refreshed += 1
                except Exception as e:
                    logging.warning(f"Ошибка фонового обновления для user_id={user_id}: {e}")

                if idx + 1 < len(user_ids):
                    await asyncio.sleep(2.0)

            logging.info(f"🔄 Фоновое автообновление (15 мин): обновлено {refreshed}/{len(user_ids)} пользователей")
        except Exception as e:
            logging.error(f"❌ Ошибка в задаче фонового автообновления: {e}")
