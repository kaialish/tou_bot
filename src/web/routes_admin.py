"""
Маршруты панели администратора WebApp.
"""
import asyncio
import time

import httpx
from aiohttp import web

from src.config import ADMIN_IDS, LOGIN_URL, get_headers, get_kz_now
from src.database import (
    get_users_stats,
    is_maintenance_active,
    set_maintenance_status,
)
from src.services.admin_alerts import broadcast_maintenance_notice, set_portal_status


async def handle_admin_stats(request: web.Request) -> web.Response:
    """Возвращает системную и пользовательскую статистику для админ-панели Mini App."""
    user_id_param = request.query.get("user_id", "")
    is_demo = request.query.get("demo", "") == "1" or user_id_param == "demo"
    user_id = int(user_id_param) if user_id_param.isdigit() else None

    if not is_demo and (not user_id or user_id not in ADMIN_IDS):
        return web.json_response({"status": "error", "message": "Доступ запрещен"}, status=403)

    count, logins = await get_users_stats()
    maint = await is_maintenance_active()
    now_kz = get_kz_now().strftime("%d.%m.%Y в %H:%M:%S")

    return web.json_response({
        "status": "ok",
        "total_users": count,
        "logins": logins,
        "is_maintenance": maint,
        "server_time": now_kz,
        "admin_id": user_id or "demo"
    })


async def handle_admin_toggle_maintenance(request: web.Request) -> web.Response:
    """Переключает статус технического обслуживания через админ-панель Mini App."""
    user_id_param = request.query.get("user_id", "")
    is_demo = request.query.get("demo", "") == "1" or user_id_param == "demo"
    user_id = int(user_id_param) if user_id_param.isdigit() else None

    if not is_demo and (not user_id or user_id not in ADMIN_IDS):
        return web.json_response({"status": "error", "message": "Доступ запрещен"}, status=403)

    cur = await is_maintenance_active()
    new_status = not cur
    await set_maintenance_status(new_status)

    if not is_demo:
        asyncio.create_task(broadcast_maintenance_notice(new_status))

    return web.json_response({
        "status": "ok",
        "is_maintenance": new_status,
        "message": "Режим техобслуживания активирован" if new_status else "Режим техобслуживания отключен"
    })


async def handle_admin_ping_portal(request: web.Request) -> web.Response:
    """Реальная проверка доступности портала tou.edu.kz."""
    user_id_param = request.query.get("user_id", "")
    is_demo = request.query.get("demo", "") == "1" or user_id_param == "demo"
    user_id = int(user_id_param) if user_id_param.isdigit() else None

    if not is_demo and (not user_id or user_id not in ADMIN_IDS):
        return web.json_response({"status": "error", "message": "Доступ запрещен"}, status=403)

    t0 = time.monotonic()
    timeout = httpx.Timeout(6.0, connect=4.0)
    try:
        async with httpx.AsyncClient(headers=get_headers(), follow_redirects=True, timeout=timeout) as client:
            resp = await client.get(LOGIN_URL)
        ms = int((time.monotonic() - t0) * 1000)

        if resp.status_code >= 500:
            reason = f"Сервер ToU вернул HTTP {resp.status_code}"
            set_portal_status(True, reason)
            return web.json_response({"status": "ok", "portal_ok": False, "http_status": resp.status_code, "latency_ms": ms, "message": f"{reason} ❌"})

        html_lower = resp.text.lower()
        has_login_form = ("user" in html_lower and "password" in html_lower)
        is_maint_page = any(w in html_lower for w in ("технические работы", "тех. работы", "сервис временно недоступен", "maintenance"))

        if resp.status_code == 200 and has_login_form and not is_maint_page:
            set_portal_status(False)
            return web.json_response({
                "status": "ok",
                "portal_ok": True,
                "http_status": 200,
                "latency_ms": ms,
                "message": f"tou.edu.kz работает (HTTP 200, {ms} мс) ✅",
            })

        reason = "На сайте техработы или отсутствует форма входа" if is_maint_page or not has_login_form else f"HTTP {resp.status_code}"
        set_portal_status(True, reason)
        return web.json_response({
            "status": "ok",
            "portal_ok": False,
            "http_status": resp.status_code,
            "latency_ms": ms,
            "message": f"tou.edu.kz не работает ({reason}) ❌",
        })
    except (httpx.TimeoutException, httpx.ConnectTimeout, httpx.ReadTimeout) as e:
        ms = int((time.monotonic() - t0) * 1000)
        reason = f"Таймаут ({type(e).__name__})"
        set_portal_status(True, reason)
        return web.json_response({"status": "ok", "portal_ok": False, "http_status": 0, "latency_ms": ms, "message": f"tou.edu.kz не отвечает: {reason} ❌"})
    except Exception as e:
        ms = int((time.monotonic() - t0) * 1000)
        reason = type(e).__name__
        set_portal_status(True, reason)
        return web.json_response({"status": "ok", "portal_ok": False, "http_status": 0, "latency_ms": ms, "message": f"Ошибка соединения: {reason} ❌"})
