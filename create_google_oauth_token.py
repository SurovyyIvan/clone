import os
from settings import settings
from adapters.driveAdapter import DRIVE_SETTINGS
from pydrive2.auth import GoogleAuth
import logging

# ===============
# Внутренний скрипт для работы с Google Drive. Генерирует новый токен с помощью консоли, если прошлый отсутвует/поврежден
# ТОЛЬКО ДЛЯ ГЕНЕРАЦИИ ТОКЕНА, НЕЛЬЗЯ ИСПОЛЬЗОВАТЬ В ПРОД СРЕДЕ
# ===============

logger = logging.getLogger(__name__)

def perform_new_connection() -> None:
        """
        ТОЛЬКО ДЛЯ РАЗРАБОТЧИКА
        Повторное соединение с Google Drive.
        """
        json_string = settings.GOOGLE_CREDENTIALS
    
        if not os.path.exists('client_secrets.json'):
            with open('client_secrets.json', 'w') as f:
                # Записываем JSON-строку в файл
                f.write(json_string)

        try:
            gauth = GoogleAuth(settings=DRIVE_SETTINGS)
            
            auth_url = gauth.GetAuthUrl()

            logger.warning(f"Перейдите по ссылке для аутефикации гугл диска: {auth_url}")
            code = input("Введите код авторизации: ").strip()
            gauth.Auth(code)

            gauth.SaveCredentialsFile(DRIVE_SETTINGS["save_credentials_file"])
                
            logger.info("Аутентификация успешно завершена! Токен сохранен.")
        except Exception as e:
            logger.error(f"Ошибка при аутентификации: {e}")


if (__name__ == "__main__"):
    perform_new_connection()