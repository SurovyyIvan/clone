from settings import settings
import requests
from datetime import datetime
import logging

BUDGET_CHAT_ID = settings.BUDGET_CHAT_ID
TELEGRAM_BOT_TOKEN = settings.TELEGRAM_BOT_TOKEN
SHEETS_LOG_LLM_COSTS = settings.SHEETS_LOG_LLM_COSTS
SLACK_WEBHOOK = settings.SLACK_WEBHOOK

logger = logging.getLogger(__name__)

class BudgetAlert:
    def __init__(self, budget: float):
        self.budget = budget
    
    def check_budget(self, data: dict) -> bool:
        """
        Проверяет превышение бюджета

        :param data: Словарь с данными
        :return: True, если превышение бюджета, False иначе
        """
        total_costs = 0
        for model in data:
            total_costs += data[model]['total_cost_usd']

        if total_costs > self.budget:
            message = self._generate_alert_message(total_costs)

            self._send_alerts(message)
            return True
        
        return False

    def _send_alerts(self, message):
        """
        Проверить каналы и отправить сообщения
        :param message: Сообщение
        """
        if TELEGRAM_BOT_TOKEN and BUDGET_CHAT_ID:
            self._send_alert_telegram(message)
        else:
            logger.warning("Бюджет превышен, но не удалось отправить сообщение в Telegram. Проверьте окружение")
            
        if SLACK_WEBHOOK:
            self._send_alert_slack(message)
        else:
            logger.warning("Бюджет превышен, но не удалось отправить сообщение в Slack. Проверьте окружение")

    
    def _send_alert_telegram(self, message):
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            'chat_id': BUDGET_CHAT_ID,
            'text': message,
            'parse_mode': 'HTML'
        }
        try:
            response = requests.post(url, data=payload)
            return response.status_code == 200
        except Exception as e:
            logger.error(f"Ошибка отправки BudgetAlert в Telegram: {e}")
            return False
    
    def _send_alert_slack(self, message):
        url = SLACK_WEBHOOK
        payload = {
            "text": message,
            "username": "Budget Bot",
            "icon_emoji": ":money_with_wings:"
        }
        try:
            response = requests.post(url, json=payload)
            return response.status_code == 200
        except Exception as e:
            logger.error(f"Ошибка отправки BudgetAlert в Telegram: {e}")
            return False
        
    def _generate_alert_message(self, total_cost):
        """Генерация сообщения для алёрта"""
        date = datetime.now().strftime('%Y-%m-%d')
        budget_exceeded = total_cost - self.budget
        
        message = f"🚨 <b>ПРЕВЫШЕНИЕ БЮДЖЕТА</b> 🚨\n\n"
        message += f"Дата: {date}\n"
        message += f"Общая стоимость: ${total_cost:.4f}\n\n"
        

        message += f"📊 <b>Добавлена агрегированая статистика, посмотрите таблицу {SHEETS_LOG_LLM_COSTS}</b>:\n"
        message += f"   • Потрачено: ${total_cost:.4f}\n"
        message += f"   • Лимит: ${self.budget:.4f}\n"
        message += f"   • Превышение: ${budget_exceeded:.4f}\n\n"
        
        message += "⚠️ Примите меры!"
        return message