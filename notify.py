from typing import List, Dict
from telegram_bot import send_card
import logging
from llm.providers.openai_client import llm
import json

def notify_hr(student_id: int, hr_id: int, diffs: List[Dict[str, str]]) -> bool:
    """
    Отправляет карточку HR с диффами для проверки паспорта.
    """
    try:
        prompt = (
            "Ты — HR-ассистент. Сформируй краткую карточку для HR "
            "на основе найденных расхождений в данных паспорта кандидата.\n"
            "Формат вывода:\n"
            "- В начале 1-2 предложения, что именно не совпадает.\n"
            "- Потом в виде списка diffs: поле, ожидалось, распознано, схожесть.\n"
            "- Не используй Markdown, только обычный текст.\n\n"
            f"Diffs: {json.dumps(diffs, ensure_ascii=False, indent=2)}"
        )

        messages = [{"role": "user", "content": prompt}]
        response = llm.chat(messages=messages, model="gpt-4o-mini")

        card_text = response.content.strip()

        card = {
            "text": card_text,
            "buttons": [
                {"label": "Подтвердить", "callback_data": f"passport_ok_{student_id}"},
                {"label": "Запросить повторное фото", "callback_data": f"passport_reupload_{student_id}"},
                {"label": "Уточнить поле First Name", "callback_data": f"clarify_first_name_{student_id}"},
                {"label": "Уточнить поле Last Name", "callback_data": f"clarify_last_name_{student_id}"},
                {"label": "Уточнить поле Date of birth", "callback_data": f"clarify_date_of_birth_{student_id}"},
                {"label": "Уточнить поле Passport number", "callback_data": f"clarify_passport_number_{student_id}"},
                {"label": "Уточнить поле Identification number", "callback_data": f"clarify_identification_number_{student_id}"},
                {"label": "Уточнить поле Expiry date", "callback_data": f"clarify_expiry_date_{student_id}"},
                {"label": "Уточнить поле Nationality", "callback_data": f"clarify_nationality_{student_id}"}
            ]
        }

        # 3. Отправляем карточку HR
        send_card(chat_id=hr_id, card=card)

        logging.info(f"✅ Карточка направлена HR {hr_id}")
        return True

    except Exception as e:
        logging.error(f"Ошибка в notify_hr: {e}", exc_info=True)
        return False
