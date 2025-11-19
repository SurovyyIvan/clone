import os
from pydrive2.auth import GoogleAuth
from pydrive2.drive import GoogleDrive
from pydrive2.files import ApiRequestError, GoogleDriveFile
from io import BytesIO
import logging
from settings import settings

logger = logging.getLogger(__name__)

CLIENT_CONFIG_FILE = "client_secrets.json"
TOKEN_FILE = "token.json"

DRIVE_SETTINGS = {
    "client_config_backend": "file",
    "client_config_file": CLIENT_CONFIG_FILE,
    "save_credentials": True,
    "save_credentials_backend": "file",
    "save_credentials_file": TOKEN_FILE,
    "get_refresh_token": True,
    "oauth_scope": ['https://www.googleapis.com/auth/drive'],
    "auth_method": "commandline"
}


def _setup_files():
    json_string = settings.GOOGLE_CREDENTIALS
    token_string = settings.DRIVE_TOKEN_JSON

    if not os.path.exists(CLIENT_CONFIG_FILE):
        with open(CLIENT_CONFIG_FILE, 'w') as f:
            f.write(json_string)

    if not os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, 'w') as f:
            f.write(token_string)


class DriveAdapter:
    def __init__(self):
        self.gauth = None
        _setup_files()
        self.__SETTINGS = DRIVE_SETTINGS

    def authenticate_drive(self) -> GoogleAuth | None:
        """
        Проходит аутентификацию и возвращает объект для работы с Диском.
        """
        try:
            gauth = GoogleAuth(settings=self.__SETTINGS)
            credentials_file = self.__SETTINGS["save_credentials_file"]
            needs_auth = False

            if os.path.exists(credentials_file):
                try:
                    gauth.LoadCredentialsFile(credentials_file)

                    if gauth.credentials is None:
                        logger.info(
                            "Файл credentials существует, но невалиден")
                        needs_auth = True
                    elif gauth.access_token_expired:
                        logger.info("Токен истек, пытаемся обновить...")
                        try:
                            gauth.Refresh()
                            gauth.SaveCredentialsFile(credentials_file)
                            logger.info("Токен успешно обновлен")
                        except Exception as refresh_error:
                            logger.warning(
                                f"Не удалось обновить токен: {refresh_error}")
                            needs_auth = True
                    else:
                        gauth.Authorize()
                        logger.info("Используются существующие credentials")

                except Exception as load_error:
                    logger.warning(
                        f"Ошибка загрузки credentials: {load_error}")
                    needs_auth = True
            else:
                logger.info(
                    "Файл credentials не найден, начинаем новую аутентификацию")
                needs_auth = True

            if needs_auth:
                logger.error(
                    "Отсутствует токен или они поврежден. Прочитайте README для генерации нового токена")

            self.gauth = gauth

        except Exception as e:
            logger.error(f"Критическая ошибка при аутентификации: {e}")

    def _create_folder(self, folder_name: str) -> GoogleDriveFile:
        """
        Создает папку на Диске.
        """
        if self.gauth is None:
            logger.error(
                "Необходимо выполнить аутентификацию перед использованием методов диска")
            return None

        try:
            drive = GoogleDrive(self.gauth)
            folder_metadata = {
                'title': folder_name,
                'mimeType': 'application/vnd.google-apps.folder'
            }

            folder = drive.CreateFile(folder_metadata)
            folder.Upload()
            logger.info(
                f"Папка {folder_name} успешно создана! ID: {folder['id']}")

            folder.InsertPermission({
                'type': 'anyone',
                'value': 'anyone',
                'role': 'reader'
            })

            return folder

        except ApiRequestError as e:
            logger.error(f"Ошибка при создании папки: {e}")
            return None

    def duplicate_drive_folder(self, folder_id: str, new_folder_name: str) -> str:
        """
        Дублирует папку на Диске.
        Returns:
            str: Шеринг ссылка на файл
        """
        if self.gauth is None:
            logger.error(
                "Необходимо выполнить аутентификацию перед использованием методов диска")
            return {}

        try:
            drive = GoogleDrive(self.gauth)
            source_folder = drive.ListFile(
                {'q': f"'{folder_id}' in parents and trashed=false"}).GetList()

            new_folder = self._create_folder(new_folder_name)
            destination_folder_id = new_folder['id']

            for file_item in source_folder:
                try:
                    if file_item['mimeType'] == 'application/vnd.google-apps.folder':
                        logger.warning(
                            f"Пропускаем вложенную папку: {file_item['title']}")
                        continue

                    file_item.Copy(target_folder=new_folder,
                                   new_title=file_item['title'])
                    logger.debug(
                        f"Copied '{file_item['title']}' to '{destination_folder_id}'")

                except Exception as e:
                    logger.error("Ошибка при дублировании папки: ", e)

            return new_folder['alternateLink']

        except Exception as e:
            logger.error(f"Ошибка при получении папки: {e}")
            return {}

    def upload_file_to_drive(self, pdf_bytes: bytes, filename: str, folder_id: str | None = None, make_public: bool = True) -> dict:
        """Загружает PDF из памяти (bytes) на Google Drive и возвращает ссылку для просмотра.

        Args:
            filename (str): Имя файла на Диске
            pdf_bytes (bytes): Содержимое файла (bytes)
            folder_id (str, optional): ID папки для загрузки. Если None - файл в корне.
            make_public (bool): Сделать файл публично доступным для просмотра

        Returns:
            dict: {'success': bool, 'file_id': str, 'view_url': str, 'error': str}
        """
        try:
            drive = GoogleDrive(self.gauth)
            file_metadata = {
                'title': filename,
                'mimeType': 'application/pdf'
            }

            if folder_id:
                file_metadata['parents'] = [{'id': folder_id}]

            file = drive.CreateFile(file_metadata)
            file.content = BytesIO(pdf_bytes)
            file.Upload()

            logger.info(f"Файл {filename} успешно загружен! ID: {file['id']}")

            view_url = None
            if make_public:
                try:
                    file.InsertPermission({
                        'type': 'anyone',
                        'role': 'reader',
                        'value': 'anyone',
                        'withLink': True
                    })
                    view_url = f"https://drive.google.com/file/d/{file['id']}/view?usp=sharing"

                    return {
                        'success': True,
                        'error': None,
                        'file_id': file['id'],
                        'view_url': view_url
                    }

                except Exception as perm_error:
                    logger.error(
                        f"Ошибка при настройке прав доступа: {perm_error}")
                    view_url = f"https://drive.google.com/file/d/{file['id']}/view"
            else:
                view_url = f"https://drive.google.com/file/d/{file['id']}/view"

            return {
                'success': True,
                'file_id': file['id'],
                'view_url': view_url,
                'error': None
            }

        except ApiRequestError as e:
            error_msg = f"Ошибка API Google Drive: {e}"
            logger.error(error_msg)
            return {
                'success': False,
                'file_id': None,
                'view_url': None,
                'error': error_msg
            }

        except Exception as e:
            error_msg = f"Общая ошибка: {e}"
            logger.error(error_msg)
            return {
                'success': False,
                'file_id': None,
                'view_url': None,
                'error': error_msg
            }

    def download_file_from_drive(self, file_id: str) -> bytes:
        """Загружает файл с Google Drive по file_id и возвращает его содержимое в виде bytes.

        Args:
            file_id (str): ID файла в Google Drive

        Returns:
            bytes: Содержимое файла в виде bytes

        Raises:
            ValueError: Если file_id пустой или None
            RuntimeError: Если не выполнена аутентификация
            FileNotFoundError: Если файл не найден или нет доступа
            ConnectionError: При сетевых ошибках
            Exception: При других критических ошибках
        """
        if not file_id or not isinstance(file_id, str):
            error_msg = "file_id не может быть пустым или None"
            logger.error(error_msg)
            raise ValueError(error_msg)

        if self.gauth is None:
            error_msg = "Необходимо выполнить аутентификацию перед использованием методов диска"
            logger.error(error_msg)
            raise RuntimeError(error_msg)

        try:
            logger.info(f"Начинаем загрузку файла с ID: {file_id}")

            drive = GoogleDrive(self.gauth)
            file = drive.CreateFile({'id': file_id})

            try:
                file.FetchMetadata()
                logger.debug(
                    f"Метаданные файла получены: {file['title']}, размер: {file.get('fileSize', 'неизвестно')}")
            except ApiRequestError as fetch_error:
                if fetch_error.status_code == 404:
                    error_msg = f"Файл с ID {file_id} не найден"
                    logger.error(error_msg)
                    raise FileNotFoundError(error_msg) from fetch_error
                elif fetch_error.status_code == 403:
                    error_msg = f"Нет доступа к файлу с ID {file_id}"
                    logger.error(error_msg)
                    raise FileNotFoundError(error_msg) from fetch_error
                else:
                    error_msg = f"Ошибка API при получении метаданных файла: {fetch_error}"
                    logger.error(error_msg)
                    raise ConnectionError(error_msg) from fetch_error

            try:
                content_buffer = BytesIO()
                file.GetContentIOBuffer(content_buffer)
                content_buffer.seek(0)
                content_bytes = content_buffer.read()

                if len(content_bytes) == 0:
                    logger.warning(
                        "GetContentIOBuffer вернул 0 байт, пробуем альтернативный способ...")

                    import requests

                    access_token = self.gauth.credentials.access_token
                    headers = {'Authorization': f'Bearer {access_token}'}

                    download_url = f"https://www.googleapis.com/drive/v3/files/{file_id}?alt=media"

                    response = requests.get(download_url, headers=headers)

                    if response.status_code == 200:
                        content_bytes = response.content
                        logger.info(
                            f"Альтернативная загрузка успешна: {len(content_bytes)} байт")
                    else:
                        error_msg = f"Ошибка при альтернативной загрузке: HTTP {response.status_code}"
                        logger.error(error_msg)
                        raise ConnectionError(error_msg)

                logger.info(
                    f"Файл {file_id} успешно загружен, размер: {len(content_bytes)} байт")
                return content_bytes

            except ApiRequestError as download_error:
                if download_error.status_code == 403:
                    error_msg = f"Нет прав на скачивание файла с ID {file_id}"
                    logger.error(error_msg)
                    raise FileNotFoundError(error_msg) from download_error
                elif download_error.status_code == 404:
                    error_msg = f"Файл с ID {file_id} не найден при загрузке"
                    logger.error(error_msg)
                    raise FileNotFoundError(error_msg) from download_error
                else:
                    error_msg = f"Ошибка API при загрузке файла: {download_error}"
                    logger.error(error_msg)
                    raise ConnectionError(error_msg) from download_error

        except (ValueError, RuntimeError, FileNotFoundError, ConnectionError):
            raise
        except Exception as e:
            error_msg = f"Критическая ошибка при загрузке файла {file_id}: {e}"
            logger.error(error_msg)
            raise Exception(error_msg) from e
