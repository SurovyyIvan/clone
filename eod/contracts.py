from datetime import date
from dependencies import get_sheets

_sa = get_sheets()

def get_all_trios():
    return _sa.get_trios()

def get_slots_for_trio(trio_id: str, day: date):
    return _sa.get_slots(trio_id, day)

def upsert_eod_ticket(trio_id: str, day: date, mentor_chat_id: int, status: str, ping_count: int = 0, ack_by=None):
    return _sa.upsert_eod_ticket(trio_id, day.isoformat(), mentor_chat_id, status, ping_count, ack_by)

def get_eod_ticket(trio_id: str, day: date):
    return _sa.get_eod_ticket(trio_id, day.isoformat())

def mark_day_closed(trio_id: str, day: date, ack_by: str):
    return _sa.mark_day_closed(trio_id, day.isoformat(), ack_by)

def append_to_master_log(items: list[dict]):
    return _sa.append_to_master_log(items)

def get_trio_by_id(trio_id: str):
    for t in _sa.get_trios():
        tid = str(t.get("trio_id") or t.get("id") or "").strip()
        if tid == str(trio_id):
            return t
    return None

def get_trios_for_mentor(mentor_chat_id: int):
    out = []
    for t in _sa.get_trios():
        try:
            mid = int(t.get("mentor_chat_id"))
        except Exception:
            continue
        if mid == int(mentor_chat_id):
            out.append(t)
    return out

