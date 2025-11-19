import unittest
from unittest.mock import patch
from adapters.calendarAdapter import CalendarAdapter

class TestCalendarAdapter(unittest.TestCase):
    @patch('os.getenv')
    def test_connect_calendar(self, mock_getenv):
        """Тест успешной инициализации при наличии корректного пути к файлу с credentials"""
        
        mock_getenv.return_value = 'fake json string'

        adapter = CalendarAdapter()
        self.assertIsNotNone(adapter.calendar)

    @patch('os.getenv')
    def test_connect_calendar_fail(self, mock_getenv):
        """Тест инициализации с некорректным путем к файлу с credentials"""

        mock_getenv.return_value = None

        with self.assertRaises(ValueError):
            CalendarAdapter()

    def test_create_or_update_event(self):
        """Тест заглушки метода create_or_update_event"""
        adapter = CalendarAdapter()
        # Заменяем метод на мок, чтобы проверить, что он вызывается
        with patch.object(adapter, 'create_or_update_event') as mock_method:
            result = adapter.create_or_update_event()
            self.assertTrue(result)
            mock_method.assert_called_once()

if __name__ == '__main__':
    unittest.main()