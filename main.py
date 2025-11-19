from fastapi import FastAPI, BackgroundTasks, Depends, HTTPException, status, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import PlainTextResponse
import logging
import secrets
import os
from cachetools import TTLCache
from contextlib import asynccontextmanager
from datetime import datetime, timezone, date
from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from orchestrator import langgraph_orchestrator, get_role_by_user_id
from telegram_bot import send_markdown_safe
from telegram_models import TelegramUpdate
from reqs import OrchestratorRequest, ReminderRequest
from scheduler import (
    scheduler,
    schedule_dynamic_reminder,
    init_all_jobs,
    start as sched_start,
    shutdown as sched_shutdown,
)
from dependencies import get_sheets
from telemetry.otel_instruments import setup_opentelemetry
from telemetry.telemetry_logger import setup_logger
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from settings import settings

from llm.aggregator_tools.aggregator_sheduler import AggSсheduler

sheets_adapter = get_sheets()

# AggSсheduler(interval_minutes=5) # запуск LLM COST логирования


# управление запуском и остановкой scheduler
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Инициализируем OpenTelemetry
    setup_opentelemetry()
    # Инициализируем Логирование
    setup_logger()
    AggSсheduler(interval_minutes=5)

    init_all_jobs()
    sched_start()

    sheets_adapter.append_to_master_log(
        [
            {
                "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "actor": "scheduler",
                "user_telegram_id": 0,
                "action": "scheduler_started",
                "details": "",
            }
        ]
    )
    try:
        yield
    finally:
        sched_shutdown()
        sheets_adapter.append_to_master_log(
            [
                {
                    "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                    "actor": "scheduler",
                    "user_telegram_id": 0,
                    "action": "scheduler_stopped",
                    "details": "",
                }
            ]
        )


# создание FastAPI приложения
app = FastAPI(lifespan=lifespan)

FastAPIInstrumentor.instrument_app(app)

# Убрана так как реализована в setup_logger
# logging.basicConfig(level=logging.INFO)


# создание HTTPBasic для авторизации
security = HTTPBasic()
PASSWORD = settings.PASSWORD
USERNAME = settings.USERNAME
WEBHOOK_TOKEN = settings.WEBHOOK_TOKEN


def get_current_user(credentials: HTTPBasicCredentials = Depends(security)):
    correct_username = secrets.compare_digest(credentials.username, USERNAME)
    correct_password = secrets.compare_digest(credentials.password, PASSWORD)
    if not (correct_username and correct_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


# создание Limiter для ограничения количества запросов
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter


# обработчик ошибки RateLimitExceeded
@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return PlainTextResponse("Too many requests", status_code=429)


# кэш для обновлений
processed_updates = TTLCache(maxsize=10_000, ttl=86400)


def _orchestrate_update(update: TelegramUpdate, force: bool = False) -> None:
    try:
        update_id = update.update_id
        if update_id in processed_updates and not force:
            logging.info(f"Skipping already processed update_id={update_id}")
            return
        if force:
            logging.info(f"Force reprocessing update_id={update_id}")
        processed_updates[update_id] = update

        message = update.message
        if not message:
            return

        user_id = message.from_.id if message.from_ else message.chat.id
        chat_id = message.chat.id
        text = message.text or ""

        role = get_role_by_user_id(user_id)
        file_id = None

        if message.photo:
            file_id = message.photo[-1].file_id
            logging.info(f"Received photo from user_id={user_id}, file_id={file_id}")

        elif message.document:
            file_id = message.document.file_id
            logging.info(
                f"Received document from user_id={user_id}, file_id={file_id}, "
            )

        reply_to = message.reply_to_message
        reply_message_id = reply_to.message_id if reply_to else None
     
        request = OrchestratorRequest(
            user_id=user_id,
            role=role,
            chat_id=chat_id,
            text=text or message.caption or "",
            reply_to_message_id=reply_message_id,
        )

        response_text = langgraph_orchestrator(request)
        send_markdown_safe(chat_id, response_text)

    except Exception as exc:
        logging.exception(f"Failed to process update: {exc}")


def validate_webhook_request(request: Request):
    token = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
    if not token or token != WEBHOOK_TOKEN:
        raise HTTPException(status_code=403, detail="Invalid or missing token")


# обработка обновлений от Telegram
@app.post("/webhook")
async def telegram_webhook(
    request: Request, update: TelegramUpdate, background_tasks: BackgroundTasks
):
    validate_webhook_request(request)  # Временно закомментировано для отладки
    logging.info(f"Received Telegram update: {update.update_id}")
    background_tasks.add_task(_orchestrate_update, update, force=False)
    return {"status": "ok"}


@app.post("/reprocess_update")
async def reprocess_update(update_id: int, username: str = Depends(get_current_user)):
    update = processed_updates.get(update_id)
    if not update:
        raise HTTPException(status_code=404, detail="Update not found")
    _orchestrate_update(update, force=True)
    return {"status": "reprocessed", "update_id": update_id}


# планирование напоминаний
@app.post("/schedule/reminder")
async def schedule_reminder(request: ReminderRequest):
    schedule_dynamic_reminder(request.chat_id, request.text, request.in_minutes)
    return {"status": "scheduled"}


# проверка здоровья
@app.get("/healthz", response_class=PlainTextResponse)
async def healthz():
    return "OK"


# проверка готовности
@app.get("/readyz", response_class=PlainTextResponse)
async def readyz():
    try:
        _ = scheduler.get_jobs()
        return "OK"
    except Exception:
        return PlainTextResponse("NOT READY", status_code=503)


ENV = settings.ENV


def get_rate_limit():
    return "5/minute" if ENV == "prod" else "100/minute"


# информация о пользователе
@app.get("/state")
@limiter.limit(get_rate_limit())
async def state(
    request: Request, user_id: int, username: str = Depends(get_current_user)
):
    student_data = sheets_adapter.get_student_by_id([user_id])
    last_msgs = (
        student_data.get("interns", [{}])[0].get("message_history")
        if student_data
        else None
    )
    stage = student_data.get("interns", [{}])[0].get("stage") if student_data else None
    flags = student_data.get("interns", [{}])[0].get("flags") if student_data else None
    return {
        "user_id": user_id,
        "stage": stage,
        "flags": flags,
        "last_msgs": last_msgs,
    }


# последние логи
@app.get("/logs")
@limiter.limit("5/minute")
async def logs(
    request: Request, limit: int = 50, username: str = Depends(get_current_user)
):
    events = sheets_adapter.get_master_log(limit)
    return {"events": events, "count": len(events)}
