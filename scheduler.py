# scheduler.py
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.background import BackgroundScheduler

from dependencies import get_sheets
from telegram_bot import send_markdown_safe

JOBSTORE_URL = os.getenv("APScheduler_DB_PATH", "sqlite:///jobs.sqlite")
jobstores = {"default": SQLAlchemyJobStore(url=JOBSTORE_URL)}
scheduler = BackgroundScheduler(jobstores=jobstores)

sheets_adapter = get_sheets()

def cron_job() -> None:
    """Ежедневный пинг (демонстрация, что шедулер жив)."""
    sheets_adapter.append_to_master_log([{
        "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "actor": "scheduler",
        "user_telegram_id": 0,
        "action": "morning_ping",
        "details": "",
    }])

def _date_job(chat_id: int, text: str) -> None:
    """Одноразовое напоминание."""
    send_markdown_safe(chat_id, text)
    sheets_adapter.append_to_master_log([{
        "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "actor": "scheduler",
        "user_telegram_id": chat_id,
        "action": "dynamic_reminder",
        "details": text,
    }])

def schedule_dynamic_reminder(chat_id: int, text: str, after_minutes: int = 15) -> None:
    """Запланировать одноразовое напоминание через after_minutes."""
    run_time = datetime.now() + timedelta(minutes=after_minutes)
    scheduler.add_job(
        _date_job,
        trigger="date",
        run_date=run_time,
        args=[chat_id, text],
        id=f"dynamic_reminder_{int(run_time.timestamp())}",
        replace_existing=False,
    )
    sheets_adapter.append_to_master_log([{
        "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "actor": "scheduler",
        "user_telegram_id": chat_id,
        "action": "dynamic_reminder_scheduled",
        "details": f"run_at={run_time.isoformat()} text={text}",
    }])

def init_all_jobs() -> None:
    """
    Регистрирует ВСЕ периодические задания.
    Вызывать один раз в FastAPI lifespan/startup ПЕРЕД scheduler.start().
    """
    # 1) Ежедневный пинг в 09:00
    scheduler.add_job(
        cron_job,
        trigger="cron",
        hour=9,
        minute=0,
        id="morning_ping",
        replace_existing=True,
    )

    # 2) Регистрация дневного EOD (час берётся внутри eod_service.init из settings.EOD_HOUR)
    from eod.eod_service import init as eod_init
    eod_init(scheduler)

   # 3) Тест/отладка: ежеминутный прогон EOD
   #  from eod.eod_service import eod_check
   #  scheduler.add_job(
   #      eod_check,
   #      trigger="cron",
   #      minute="*",
   #      id="eod_check_test_every_minute",
   #      replace_existing=True,
   #  )

def start() -> None:
    """Запуск шедулера (если ещё не запущен)."""
    if not scheduler.running:
        scheduler.start()
        print("[SCHED] started")

def shutdown() -> None:
    """Останов шедулера (мягко)."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        print("[SCHED] stopped")
