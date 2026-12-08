from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware, Router
from aiogram.types import CallbackQuery, Message, TelegramObject

from src.config import ADMIN_IDS
from src.database import is_maintenance_active
from .auth import router as auth_router
from .schedule import router as schedule_router
from .admin import router as admin_router
from .academic import router as academic_router
from .grades import router as grades_router
from .settings import router as settings_router
from .common import router as common_router

_MAINT_USER_MSG = (
    "🔧 <b>Проводятся технические работы</b>\n\n"
    "Сейчас бот временно недоступен. Пожалуйста, попробуйте чуть позже."
)


class MaintenanceMiddleware(BaseMiddleware):
    """Блокирует доступ обычных пользователей во время техработ (админы работают свободно)."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user and user.id not in ADMIN_IDS and await is_maintenance_active():
            if isinstance(event, CallbackQuery):
                await event.answer("🔧 Сейчас проводятся технические работы. Попробуйте позже.", show_alert=True)
            elif isinstance(event, Message):
                await event.answer(_MAINT_USER_MSG, parse_mode="HTML")
            return None
        return await handler(event, data)


main_router = Router()
main_router.message.outer_middleware(MaintenanceMiddleware())
main_router.callback_query.outer_middleware(MaintenanceMiddleware())
main_router.include_router(auth_router)
main_router.include_router(schedule_router)
main_router.include_router(admin_router)
main_router.include_router(academic_router)
main_router.include_router(grades_router)
main_router.include_router(settings_router)
main_router.include_router(common_router)

__all__ = ["main_router"]
