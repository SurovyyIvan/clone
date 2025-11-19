from typing import Callable, Optional
from reqs import OrchestratorRequest
from agents import intro_agent, tech_agent, head_interview_agent, contract_agent
from dependencies import get_sheets, get_supervisor
from datetime import datetime
import uuid # Import uuid for generating trace_id

from eod import contracts
from eod.commands import cmd_ack
from datetime import datetime, timezone, date
from llm.providers.openai_client import llm
import json, logging

db = get_supervisor()
sheets_adapter = get_sheets()

def _handle_cmd_ack(text: str, chat_id: int) -> str:
    parts = text.split()
    if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
        return "Использование: `/ack <trio_id>`"

    trio_id = int(parts[1])

    # если уже закрыт — сообщаем и выходим
    t = contracts.get_eod_ticket(str(trio_id), date.today())  # если нужен ISO — поставь .isoformat()
    if t and t.get("status") == "closed":
        return f"На сегодня EOD по тройке {trio_id} уже закрыт ✅"

    reply = cmd_ack(trio_id, chat_id)
    return reply

def handle_command(request: OrchestratorRequest) -> Optional[str]:
    text = (request.text or "").strip()
    if not text:
        return None

    lower = text.lower()
    if lower.startswith("/ack"):
        return _handle_cmd_ack(text, request.chat_id)

    return None

def get_role_by_user_id(user_id: int) -> str:
    data = sheets_adapter.get_student_data(user_id, "Users")
    if not data:
        return "intern"
    return data.get("role", "intern")

def _find_student_id(hr_id: int, reply_to_message_id: int | None):
    """Пытается найти ID кандидата по reply, иначе по активным событиям."""
    if reply_to_message_id:
        sql = """
            SELECT student_id
            FROM events
            WHERE action = 'ask_hr_offer_params'
              AND CAST(json_extract(payload_json, '$.hr_id') AS INTEGER) = ?
              AND CAST(json_extract(payload_json, '$.message_id') AS INTEGER) = ?
            LIMIT 1
        """
        row = db.con.execute(sql, [hr_id, reply_to_message_id]).fetchone()
        if row:
            return row[0]

    sql_active = """
        SELECT student_id
        FROM events
        WHERE action = 'ask_hr_offer_params'
          AND CAST(json_extract(payload_json, '$.hr_id') AS INTEGER) = ?
        ORDER BY ts DESC
    """
    rows = db.con.execute(sql_active, [hr_id]).fetchall()
    student_ids = list({r[0] for r in rows})

    logging.info(f"[Orchestrator] Finding stident: {student_ids}.")

    if len(student_ids) == 1:
        return student_ids[0]
    return None

def match_candidate_with_llm(hr_text: str, candidates: list[dict]) -> Optional[int]:
    """
    Сопоставляет имя кандидата, написанное HR, с именами из таблицы.
    Возвращает student_id или None.
    """
    system_prompt = """
    Ты — ассистент HR, который помогает сопоставить имя кандидата,
    написанное HR (на русском, английском или с ошибками), 
    с записями из таблицы, где имена указаны в паспортной форме (на английском).

    Нужно выбрать наиболее вероятное совпадение.
    Верни строго JSON вида: {"match": <id>} или {"match": null}, если не уверен.
    """

    candidate_list_str = "\n".join([
        f"- {c['id']}: {c['name_en']}" for c in candidates
    ])

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Сообщение от HR: '{hr_text}'"},
        {"role": "user", "content": f"Список кандидатов:\n{candidate_list_str}"}
    ]

    response = llm.chat(messages=messages, model="gpt-4o-mini")
    try:
        parsed = json.loads(response.content)
        match_id = parsed.get("match")
        if match_id and any(str(c["id"]) == str(match_id) for c in candidates):
            logging.info(f"[Orchestrator] Find candidate: {match_id}.")
            return match_id
    except Exception:
        logging.error("[Orchestrator] Not find candidate.")
    return None

def clarify_hr(request: OrchestratorRequest) -> str:
    hr_id = request.chat_id

    system_prompt = """
    Ты — помощник HR.
    Нужно вежливо уточнить, для какого кандидата отправлены параметры оффера.
    Не используй markdown и списки. Пиши коротко и дружелюбно.
    """

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": request.text or ""}
    ]

    llm_response = llm.chat(
        messages=messages,
        model="gpt-4o-mini",
        temperature=0.7,
        metadata={"trace_id": str(uuid.uuid4()), "user_id": hr_id},
    )

    clar_msg = llm_response.content.strip()

    db.write_event(
        student_id=None,
        agent="orchestrator",
        action="clarify_hr_request",
        payload={
            "hr_id": hr_id,
            "initial_message": request.text,
            "clarify_message": clar_msg,
            "timestamp": datetime.now().isoformat(),
            "status": "pending",
        },
    )

    sheets_adapter.append_to_master_log([{
        "ts": datetime.now().isoformat(),
        "actor":"orchestrator",
        "user_telegram_id": request.user_id,
        "action":"clarify_hr",
        "details": f"Clarifying message for HR {request.user_id}. Message: {clar_msg}",
        }])

    logging.info(f"[Orchestrator] Generate clarifying message: {clar_msg}.")
    return clar_msg

def _find_pending_clarify(hr_id: int):
    """Возвращает последнее незавершённое уточнение от данного HR."""
    sql = """
        SELECT student_id, payload_json
        FROM events
        WHERE action = 'clarify_hr_request'
          AND json_extract(payload_json, '$.hr_id') = ?
          AND json_extract(payload_json, '$.status') = 'pending'
        ORDER BY ts DESC
        LIMIT 1
    """
    return db.con.execute(sql, [hr_id]).fetchone()

def get_active_offer_requests(hr_id: int):
    """
    Возвращает список кандидатов, для которых у данного HR
    есть активные запросы offer params (ask_hr_offer_params).

    Возвращает список словарей вида:
    [
        {"student_id": 123, "student_name": "Krautsova Veranika", "ts": "2025-11-12T18:30:00"},
        ...
    ]
    """
    sql = """
        SELECT 
            student_id,
            json_extract(payload_json, '$.student_name') AS student_name,
            ts
        FROM events
        WHERE action = 'ask_hr_offer_params'
          AND CAST(json_extract(payload_json, '$.hr_id') AS INTEGER) = ?
        ORDER BY ts DESC
    """
    rows = db.con.execute(sql, [hr_id]).fetchall()

    # Преобразуем в список словарей
    result = [
        {
            "student_id": row[0],
            "student_name": row[1] or "",
            "ts": row[2],
        }
        for row in rows
    ]
    logging.info(f"[Orchestrator] Active offer requests: {result}.")
    return result

def _resolve_pipeline(user_id: int) -> Callable[[OrchestratorRequest], str]:
    student_data = sheets_adapter.get_student_by_id([user_id])
    stage = student_data.get("interns", [{}])[0].get("stage") if student_data else None
    
    match stage:
        case 'candidate_intro':
            return intro_agent.response
        case 'candidate_tech_interview':
            return tech_agent.response
        case 'candidate_contract':
            return contract_agent.response
        case 'candidate_head_interview':
            return head_interview_agent.response
        case _: # Default to intro_agent if stage is not set or unknown
            return intro_agent.response # Added default for initial entry

def langgraph_orchestrator(request: OrchestratorRequest) -> str:
    trace_id = str(uuid.uuid4()) # Generate a unique trace_id for each request
    user_id = request.user_id
    
    # Add metadata to the request for agents to use
    request.metadata = {"trace_id": trace_id, "user_id": user_id}

    cmd_reply = handle_command(request)
    if cmd_reply is not None:
        return cmd_reply
    
    role = request.role

    # HR отправил сообщение → ищем студента
    if role == "hr":
        student_id = _find_student_id(request.chat_id, getattr(request, "reply_to_message_id", None))
    else:
        student_id = user_id

    # Нет однозначного совпадения → проверяем, не было ли уточнения
    if not student_id:
        pending = _find_pending_clarify(request.chat_id)
        if pending:
            candidates = get_active_offer_requests(request.chat_id)
            match_id = match_candidate_with_llm(request.text, candidates)

            if match_id:
                db.con.execute("""
                    UPDATE events
                    SET payload_json = json_set(payload_json, '$.status', 'resolved')
                    WHERE id = ?
                """, [pending[0]])
                db.con.commit()
                student_id = match_id

        # Если и после этого непонятно → спрашиваем у HR
        if not student_id:
            clar_msg = clarify_hr(request)
            return clar_msg

    request.user_id = student_id
    pipeline = _resolve_pipeline(request.user_id)
    if not pipeline:
        sheets_adapter.append_to_master_log([{ # Обернул словарь в список
        "ts": datetime.now().isoformat(),
        "actor":"orchestrator",
        "user_telegram_id": request.user_id,
        "action":"pipeline_error",
        "details": f"Pipeline error for user {request.user_id}. No pipeline resolved.",
        }])
        return 'Cant process this request :('
    return pipeline(request)



