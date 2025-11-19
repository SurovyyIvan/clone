import unittest
from unittest.mock import patch, MagicMock, mock_open
import os
from io import BytesIO
from adapters.driveAdapter import DriveAdapter

class TestDriveAdapter(unittest.TestCase):
    def setUp(self):
        """Настройка перед каждым тестом"""
        # Создаем экземпляр адаптера
        self.adapter = DriveAdapter()
        
        # Мокаем переменную окружения
        self.env_patcher = patch.dict(os.environ, {'GOOGLE_CREDENTIALS': '{"test": "credentials"}'})
        self.env_patcher.start()
        
    def tearDown(self):
        """Очистка после каждого теста"""
        self.env_patcher.stop()
        
        # Удаляем созданные файлы, если они есть
        for file in ['client_secrets.json', 'credentials.json']:
            if os.path.exists(file):
                os.remove(file)

    @patch('adapters.driveAdapter.GoogleAuth')
    def test_init_with_valid_credentials(self, mock_google_auth):
        """Тест инициализации с валидными учетными данными"""
        mock_google_auth.return_value = MagicMock()
        
        adapter = DriveAdapter()
        
        # Проверяем, что настройки аутентификации были установлены
        self.assertIsInstance(adapter._DriveAdapter__SETTINGS, dict)
        self.assertEqual(adapter._DriveAdapter__SETTINGS["client_config_file"], "client_secrets.json")

    @patch('os.getenv')
    def test_init_without_credentials(self, mock_getenv):
        """Тест инициализации без учетных данных"""
        mock_getenv.return_value = None

        with self.assertRaises(ValueError):
            DriveAdapter()
    
    @patch('adapters.driveAdapter.GoogleAuth')
    @patch('builtins.input')
    def test_authenticate_drive_new_token(self, mock_input, mock_google_auth):
        """Тест аутентификации с новым токеном"""
        # Мокаем GoogleAuth
        mock_gauth = MagicMock()
        mock_google_auth.return_value = mock_gauth
        mock_gauth.GetAuthUrl.return_value = "http://auth.url"
        mock_gauth.Auth.return_value = None
        mock_gauth.SaveCredentialsFile.return_value = None
        mock_gauth.credentials = None
        
        # Мокаем ввод пользователя
        mock_input.return_value = "test_code"
        
        result = self.adapter.authenticate_drive()
        
        # Проверяем, что аутентификация прошла успешно
        self.assertTrue(result)
        mock_gauth.Auth.assert_called_once_with("test_code")
        mock_gauth.SaveCredentialsFile.assert_called_once()
    
    @patch('adapters.driveAdapter.GoogleAuth')
    def test_authenticate_drive_expired_token(self, mock_google_auth):
        """Тест аутентификации с просроченным токеном"""
        # Мокаем GoogleAuth
        mock_gauth = MagicMock()
        mock_google_auth.return_value = mock_gauth
        mock_gauth.access_token_expired = True
        mock_gauth.Refresh.return_value = None
        mock_gauth.SaveCredentialsFile.return_value = None
        mock_gauth.credentials = MagicMock()
        
        result = self.adapter.authenticate_drive()
        
        # Проверяем, что токен был обновлен
        self.assertTrue(result)
        mock_gauth.Refresh.assert_called_once()
        mock_gauth.SaveCredentialsFile.assert_called_once()
if __name__ == '__main__':
    unittest.main()