import re
from typing import Literal

Language = Literal['ru', 'en']


def detect_language(text: str) -> Language:
    """Определяет язык текста на основе преобладающих символов"""
    if not text.strip():
        return 'ru'

    cyrillic_chars = len(re.findall(r'[а-яёА-ЯЁ]', text))
    latin_chars = len(re.findall(r'[a-zA-Z]', text))

    return 'en' if latin_chars > cyrillic_chars else 'ru'


class LanguageManager:
    def __init__(self, switch_threshold: int = 3):
        self.user_languages = {}
        self.switch_threshold = switch_threshold

    def get_user_language(self, user_id: str, current_message: str) -> Language:
        current_lang = detect_language(current_message)

        if user_id not in self.user_languages:
            self.user_languages[user_id] = {
                'current': current_lang,
                'counter': 0
            }
            return current_lang

        user_data = self.user_languages[user_id]

        if user_data['current'] == current_lang:
            user_data['counter'] = min(user_data['counter'] + 1, self.switch_threshold)
        else:
            user_data['counter'] = max(user_data['counter'] - 1, -self.switch_threshold)

        if abs(user_data['counter']) >= self.switch_threshold:
            user_data['current'] = current_lang
            user_data['counter'] = 0

        return user_data['current']