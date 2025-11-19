import datetime
import os.path
import tempfile
from gcsa.google_calendar import GoogleCalendar
from settings import settings

class CalendarAdapter:
    def __init__(self):
        json_string = settings.SERVICE_ACCOUNT_KEY
        
        if(not json_string):
            raise ValueError("Не указан файл с ключом для Google Cloud Service Account")

        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as temp_file:
            # Записываем JSON-строку в файл
            temp_file.write(json_string)
            temp_file_path = temp_file.name

        self.CREDENTIALS = temp_file_path

        # Логика подключения календаря
        self.calendar = True # Заглушка (не None объект)

    def connect_calendar(self):
        """ТЕСТОВАЯ функция для подключения к Google Calendar"""
        try:
            self.calendar = GoogleCalendar(
                credentials_path=self.CREDENTIALS,
                default_calendar='primary',
                read_only=False,
                open_browser=False
            )
        except Exception as e:
            print(f"Ошибка при инициализации Google Calendar: {e}")
            self.calendar = None
    
    def create_or_update_event():
       return True # Заглушка на реализацию
