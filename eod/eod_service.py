from __future__ import annotations

import os, sys
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from datetime import datetime, timedelta, date
from typing import Optional, List, Dict

from settings import settings
from dependencies import get_sheets
from telegram_bot import send_markdown_safe
import eod.contracts as contracts

sheets = get_sheets()

EOD_HOUR = settings.EOD_HOUR
EOD_ESCALATION_MINUTES = settings.EOD_ESCALATION_MINUTES
EOD_MAX_PINGS = settings.EOD_MAX_PINGS

def init(scheduler) -> None:
    """
    Регистрирует ежедневную проверку EOD в час settings.EOD_HOUR (локальное время).
    """
    hour = EOD_HOUR
    scheduler.add_job(
        eod_check,
        trigger="cron",
        hour=hour,
        minute=0,
        id="eod_check_daily",
        replace_existing=True,
    )

def eod_check(now: Optional[datetime] = None, dry_run: bool = False) -> None:
    """
    Основной проход EOD (локальное время):
      1) Собираем тройки и их слоты на сегодня.
      2) Формируем отчёт.
      3) Создаём/обновляем тикет (pending), отправляем отчёт ментору.
      4) Планируем эскалацию через EOD_ESCALATION_MINUTES.
    """
    now = now or datetime.now()
    today = now.date()

    trios = _get_all_trios_for_today(today)             # list[dict]
    slots_by_trio = _get_slots_grouped_by_trio(today)   # dict[int, list[dict]]

    for trio in trios:
        trio_id = int(trio["id"])
        mentor_chat_id = int(trio["mentor_chat_id"])
        slots = slots_by_trio.get(trio_id, [])

        if not slots:
            continue

        ticket = _get_eod_ticket(trio_id, today)  # None | dict
        if ticket and ticket.get("status") == "closed":
            continue

        report_text = _build_report(trio, slots, today)

        new_pings_count = (ticket.get("pings_count", 0) + 1) if ticket else 1
        _upsert_eod_ticket({
            "trio_id": trio_id,
            "date": today.isoformat(),
            "status": "pending",
            "last_ping_ts": now.isoformat(),
            "pings_count": new_pings_count,
            "report": report_text,
            "mentor_chat_id": mentor_chat_id,
        })

        if not dry_run:
            send_markdown_safe(mentor_chat_id, report_text)

        # Планируем первую/следующую эскалацию (повторяем до лимита в escalate_once)
        _schedule_escalation_job(
            scheduler_id=f"eod_escalate_{trio_id}_{today.isoformat()}",
            trio_id=trio_id,
            mentor_chat_id=mentor_chat_id,
            first_run=datetime.now() + timedelta(minutes=EOD_ESCALATION_MINUTES),
        )

def escalate_once(trio_id: int, mentor_chat_id: int) -> None:
    """
    Одна попытка эскалации по ЛОКАЛЬНОМУ времени:
    если не закрыто — пингуем и перепланируем до лимита EOD_MAX_PINGS.
    """
    today = datetime.now().date()

    ticket = _get_eod_ticket(trio_id, today)
    if not ticket or ticket.get("status") == "closed":
        _cancel_escalations_for(trio_id, today)
        return

    pings = int(ticket.get("pings_count", 1))
    max_pings = EOD_MAX_PINGS
    if pings >= max_pings:
        sheets.append_to_master_log([{
            "ts": datetime.now().isoformat(),
            "actor": "eod",
            "user_telegram_id": mentor_chat_id,
            "action": "eod_escalation_stopped",
            "details": f"trio={trio_id}, pings={pings}"
        }])
        _cancel_escalations_for(trio_id, today)
        return

    ping_text = f"Напоминание: закройте EOD отчёт ответом `/ack {trio_id}`."
    send_markdown_safe(mentor_chat_id, ping_text)

    _upsert_eod_ticket({
        "trio_id": trio_id,
        "date": today.isoformat(),
        "status": "pending",
        "last_ping_ts": datetime.now().isoformat(),
        "pings_count": pings + 1,
    })

    # перепланируем следующий пинг
    _schedule_escalation_job(
        scheduler_id=f"eod_escalate_{trio_id}_{today.isoformat()}",
        trio_id=trio_id,
        mentor_chat_id=mentor_chat_id,
        first_run=datetime.now() + timedelta(minutes=EOD_ESCALATION_MINUTES),
    )


def _at(name: str | None) -> str:
    """Вернёт имя с ведущим @ (если пусто — пустую строку)."""
    if not name:
        return ""
    name = name.strip()
    if not name:
        return ""
    return name if name.startswith("@") else f"@{name}"

def _build_report(trio: Dict, slots: List[Dict], day: date) -> str:
    head = f"*EOD {day.isoformat()} — Тройка #{trio['id']}*"
    lines: List[str] = []
    for s in slots:
        closed = bool(s.get("closed"))
        mark = "✅" if closed else "⚠️"
        who = _at(s.get("student_name") or f"id:{s.get('student_id')}")
        note = (s.get("comment") or "").strip()
        if not note:
            note = "задача закрыта" if closed else "не закрыто"
        lines.append(f"{mark} {who}: {note}")
    tail = f"\n\nОтветьте `/ack {trio['id']}` чтобы закрыть EOD."
    return head + "\n" + "\n".join(lines) + tail

def _schedule_escalation_job(scheduler_id: str, trio_id: int, mentor_chat_id: int, first_run: datetime) -> None:
    from scheduler import scheduler  # отложенный импорт, чтобы избежать циклических
    try:
        scheduler.remove_job(scheduler_id)
    except Exception:
        pass
    scheduler.add_job(
        escalate_once,
        trigger="date",
        run_date=first_run,
        id=scheduler_id,
        replace_existing=True,
        kwargs={"trio_id": trio_id, "mentor_chat_id": mentor_chat_id},
    )

def _cancel_escalations_for(trio_id: int, day: date) -> None:
    from scheduler import scheduler
    jid = f"eod_escalate_{trio_id}_{day.isoformat()}"
    try:
        scheduler.remove_job(jid)
    except Exception:
        pass


def _get_all_trios_for_today(d: date) -> List[Dict]:
    # contracts.get_all_trios() → [{ "trio_id", "mentor_chat_id", "members": [...] }]
    trios = contracts.get_all_trios()
    out: List[Dict] = []
    for t in trios:
        tid = str(t.get("trio_id") or t.get("id") or "").strip()
        mid = t.get("mentor_chat_id")
        if not tid or mid is None:
            continue
        out.append({"id": tid, "mentor_chat_id": int(mid)})
    return out

def _get_slots_grouped_by_trio(d: date) -> Dict[int, List[Dict]]:
    # ожидается: closed, student_name, student_id, comment
    res: Dict[int, List[Dict]] = {}
    for t in contracts.get_all_trios():
        trio_id = str(t.get("trio_id") or t.get("id"))
        slots = contracts.get_slots_for_trio(trio_id, d)
        mapped: List[Dict] = []
        for s in slots:
            mapped.append({
                "closed": s.get("closed", False),
                "student_name": s.get("owner") or s.get("student_name") or "",
                "student_id": s.get("slot_id") or s.get("student_id") or "",
                "comment": s.get("notes") or s.get("comment") or "",
            })
        if trio_id:
            res[int(trio_id)] = mapped
    return res

def _get_eod_ticket(trio_id: int, d: date) -> Optional[Dict]:
    return contracts.get_eod_ticket(str(trio_id), d)

def _upsert_eod_ticket(ticket: Dict) -> None:
    contracts.upsert_eod_ticket(
        trio_id=str(ticket["trio_id"]),
        day=date.fromisoformat(ticket["date"]),
        mentor_chat_id=int(ticket["mentor_chat_id"]),
        status=ticket["status"],
        ping_count=int(ticket.get("pings_count") or 0),
        ack_by=ticket.get("ack_by")
    )

def _update_eod_ticket_status(trio_id: int, d: date, status: str) -> None:
    if status == "closed":
        contracts.mark_day_closed(str(trio_id), d, ack_by="mentor")
    else:
        contracts.upsert_eod_ticket(str(trio_id), d, 0, status)
