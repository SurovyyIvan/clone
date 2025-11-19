import os
import logging
from telegram_bot import send_markdown_safe
from telegram_service.bot_instance import bot, dp

logger = logging.getLogger(__name__)


async def unban_member(chat_id: int, user_id: int):
    """
    Позволяет пользователю вступить в чат
    """
    await bot.unban_chat_member(chat_id=chat_id, user_id=user_id)


async def ban_member(chat_id: int, user_id: int):
    """
    Удаляет пользователя из чата
    """
    await bot.ban_chat_member(chat_id=chat_id, user_id=user_id)

    # Позволяет ему зайти позже
    await unban_member(chat_id, user_id)


async def send_and_pin_message(chat_id: int, text: str):
    """
    Отправляет и закрепляет сообщение
    Note:
        Использует стандартный aiogram метод создания сообщения
    """
    sent_message = await bot.send_message(chat_id=int(chat_id), text=str(text))
    try:
        await bot.pin_chat_message(chat_id=chat_id, message_id=sent_message.message_id)
        logger.info(f"Сообщение закреплено в чате {chat_id}")

    except Exception as e:
        logger.exception(f"Не удалось закрепить сообщение: {e}")
