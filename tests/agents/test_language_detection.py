import pytest
from agents.utils.language_detection import detect_language, LanguageManager


def test_detect_language():
    assert detect_language("Привет") == 'ru'
    assert detect_language("Hello") == 'en'
    assert detect_language("123") == 'ru'  # default
    assert detect_language("Hello и Привет") == 'ru'  # mixed


def test_language_manager():
    manager = LanguageManager(switch_threshold=2)
    user_id = "test_user"

    # Последовательные сообщения на EN
    assert manager.get_user_language(user_id, "Hello") == 'en'
    assert manager.get_user_language(user_id, "How are you?") == 'en'

    # Смешанный сценарий
    assert manager.get_user_language(user_id, "Привет") == 'en'  # Еще не переключился
    assert manager.get_user_language(user_id, "Как дела?") == 'en'
    assert manager.get_user_language(user_id, "Что делаешь?") == 'ru' # Переключился