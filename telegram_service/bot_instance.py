from aiogram import Bot, Dispatcher
from settings import settings
from aiogram import types

# =================
# Создает глобавльный объект бота
# и объект диспетчера (для обработки интеракций)
# =================

bot = Bot(token=settings.TELEGRAM_BOT_TOKEN)
dp = Dispatcher()


async def trio_bot_run():
    """Запуск бота. Начинает сканировать сообщения и отвечать"""
    await dp.start_polling(bot)


async def trio_bot_end():
    """Корректное завершение работы бота"""
    await bot.session.close()


# ======================================================
# Здесь лежит логика обработки сообщений
# Чтобы бот начал обрабатывать сообщения в группе, нужно
# 1. Вызвать `bot_instance.trio_bot_run`
# 2. Написать сообщение в любую из групп
# 3. Завершить `bot_instance.trio_bot_end`
# ======================================================


@dp.message()
async def any_message(message: types.Message):
    if message.chat.type in ["group", "supergroup"]:
        # Ваша логика на любое сообщение
        await message.answer(f"Chat ID: {message.chat}")  # Отправка сообщения
