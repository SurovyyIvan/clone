import logging
from telegram_bot import send_markdown_safe
from telegram_service.bot_instance import bot
from telegram_service.chats_servise import ban_member, send_and_pin_message


# ======================================================
# Этот файл являтся подклассом основного менеджера
# Отвечает за работу телеграм сессий
# ======================================================


logger = logging.getLogger(__name__)

RULES_TEXT = (
    "*Привет, команда! 👋*\n\n"
    "Вы были объединены в тройку для моковых собеседований.\n\n"
    "🔹 Уважайте мнения друг друга\n"
    "🔹 Говорите по очереди\n"
    "🔹 Поддерживайте конструктивный диалог\n\n"
    "_Удачи вам и продуктивного общения!_"
)


class TelegramService:
    """Класс для работы с Telegram API"""

    async def create_invite_link(self, chat_id: int) -> str:
        """Создать пригласительную ссылку"""
        try:
            invite = await bot.create_chat_invite_link(
                chat_id,
                name="Приглашение от бота в группу тестовых моков",
                creates_join_request=False,
            )
            logger.info(f"Создана ссылка для чата {chat_id}")
            return invite.invite_link
        except Exception as e:
            logger.error(f"Ошибка создания ссылки для {chat_id}: {e}")
            raise

    def send_invite_to_user(self, user_id: str, invite_link: str):
        """Отправить ссылку-приглашение пользователю"""
        try:
            send_markdown_safe(user_id, invite_link)
            logger.info(f"Ссылка отправлена пользователю {user_id}")
        except Exception as e:
            logger.error(f"Ошибка отправки ссылки пользователю {user_id}: {e}")
            raise

    async def pin_rules(self, chat_id: int):
        """Отправить и закрепить правила в чате"""
        try:
            await send_and_pin_message(chat_id, RULES_TEXT)
            logger.info(f"Правила закреплены в чате {chat_id}")
        except Exception as e:
            logger.error(f"Ошибка закрепления правил в {chat_id}: {e}")
            raise

    async def ban_user(self, chat_id: int, user_id: int):
        """Забанить пользователя из чата"""
        try:
            await ban_member(chat_id, user_id)
            logger.info(f"Пользователь {user_id} забанен в чате {chat_id}")
        except Exception as e:
            logger.error(f"Ошибка бана пользователя {user_id} в {chat_id}: {e}")
            raise
