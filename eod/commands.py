# commands.py
from datetime import datetime, date
from dependencies import get_sheets
from eod.eod_service import _cancel_escalations_for
from eod import contracts

sheets = get_sheets()

def cmd_ack(trio_id: int, chat_id: int, ack_by: str = "mentor") -> str:
    # 0) тройка существует?
    trio = contracts.get_trio_by_id(str(trio_id))
    if not trio:
        # подсказка по своим тройкам
        mine = contracts.get_trios_for_mentor(chat_id)
        hint = ""
        if mine:
            ids = ", ".join(str(t.get("trio_id") or t.get("id")) for t in mine)
            hint = f" Ваши тройки: {ids}"
        return f"Тройки с ID {trio_id} не существует.{hint}"

    # 0.1) права: закреплён ли этот ментор?
    try:
        mentor_id = int(trio.get("mentor_chat_id"))
    except Exception:
        mentor_id = None
    if mentor_id and mentor_id != int(chat_id):
        return f"У вас нет прав закрывать тройку {trio_id} (назначенный ментор: {mentor_id})."

    today = date.today()

    # 1) закрываем день в таблицах
    try:
        sheets.mark_day_closed(str(trio_id), today.isoformat(), ack_by)
    except Exception as e:
        sheets.append_to_master_log([{
            "ts": datetime.utcnow().isoformat(),
            "actor": "commands",
            "user_telegram_id": chat_id,
            "action": "eod_ack_failed",
            "details": f"trio={trio_id}, error={e}"
        }])
        return f"Ошибка при закрытии EOD для тройки {trio_id}: {e}"

    # 2) снимаем эскалации
    try:
        _cancel_escalations_for(trio_id, today)
    except Exception as e:
        sheets.append_to_master_log([{
            "ts": datetime.utcnow().isoformat(),
            "actor": "commands",
            "user_telegram_id": chat_id,
            "action": "eod_ack_cancel_escalation_failed",
            "details": f"trio={trio_id}, error={e}"
        }])

    # 3) лог и ответ
    sheets.append_to_master_log([{
        "ts": datetime.utcnow().isoformat(),
        "actor": "commands",
        "user_telegram_id": chat_id,
        "action": "eod_ack",
        "details": f"trio={trio_id} by={ack_by}"
    }])
    return f"EOD успешно закрыт для тройки {trio_id}. Спасибо!"
