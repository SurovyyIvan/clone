from typing import TypedDict, Any, List, Dict, Optional
import json, logging
from datetime import datetime 
from hashlib import sha256
import vision
from contracts import render
from llm.providers.openai_client import llm
import vision
from contracts import render
from reqs import OrchestratorRequest
from langgraph.graph import StateGraph, END
from dependencies import get_drive, get_sheets, get_supervisor
from .utils.message_history import _push_history
from telegram_bot import send_documents, send_markdown_safe
from dependencies import get_drive, get_sheets, get_supervisor
from notify import notify_hr

drive = get_drive()
drive.authenticate_drive()
sheets_adapter = get_sheets()
db = get_supervisor()

class ContractAgentState(TypedDict):
    candidate_id: int             # ID кандидата
    hr_id: int                 # ID HR
    collected_fields: dict     # собранные данные
    passport_imgs: Any       # фото паспорта
    verification_status: str     # return passport_verification
    offer_params: dict         # оффер HR
    contract_pdf_urls: dict     # ссылка на PDF
    is_service_agreement: bool  # тип документа
    signature_status: dict     # подписи кандидата
    poa_status: str           # доверенность
    reminders: Any            # напоминания
    pending_actions: List[str]      # действия, ожидающие выполнения
    last_error: str           # текст последней ошибки
    trace_id: str
    chat_id: int
    metadata: Dict[str, Any]
    current_user_message: str
    last_message: str | None
    message_history: List[Dict[str, Any]]
    summary: str
    is_hr: bool

def _norm_json(value, default):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return value or default

def _norm_str(value):
    if value is None:
        return None
    if isinstance(value, str) and value.strip() in ("", "none", "null"):
        return None
    return value

def _empty(v):
    if v is None:
        return True
    if isinstance(v, str) and v.strip().lower() in ("", "null", "none", "н/д"):
        return True
    return False

def _build_llm_messages(state: ContractAgentState, current_user_message: str, extra_user_content: Optional[str] = None) -> List[Dict[str, str]]:
    return llm.build_messages(state, current_user_message, extra_user_content)

def _clean_llm_json(text: str) -> dict:
    t = text.strip()

    if t.startswith("```json"):
        t = t[len("```json"):]
    if t.startswith("```"):
        t = t[3:]
    if t.endswith("```"):
        t = t[:-3]

    t = t.strip()
    try:
        return json.loads(t)
    except Exception:
        raise ValueError(f"Invalid LLM JSON: {text}")

def response(request: OrchestratorRequest) -> str:
    try:
        student_id = int(request.user_id)
        logging.info(f"[ContractAgent] Received request for student_id={student_id}")
        logging.info(f"[ContractAgent] {request}")

        student_data = sheets_adapter.get_student_by_id([student_id])
        existing_message_history = _norm_json(student_data.get("interns", [{}])[0].get("message_history"), []) 

        last_assistant_message = None
        for msg in reversed(existing_message_history):
            if msg.get('role') == 'assistant':
                last_assistant_message = msg.get('message')
                break

        row = sheets_adapter.get_student_data(student_id=student_id, sheet_name="Contract")
        logging.info(f"[ContractAgent] {row}")
        logging.debug(f"Loaded student data for {student_id}: {row}")

        state = {
            "candidate_id": student_id,
            "hr_id": _norm_str(row.get("hr_id")),
            "collected_fields": _norm_json(row.get("collected_fields"), {}),
            "passport_imgs": _norm_json(row.get("passport_imgs"), []),
            "verification_status": row.get("verification_status", ""),
            "offer_params": _norm_json(row.get("offer_params"), {}),
            "contract_pdf_urls": _norm_json(row.get("contract_pdf_urls"), {}),
            "is_service_agreement": str(row.get("is_service_agreement", "")).lower() == "true",
            "signature_status": _norm_json(row.get("signature_status"), {}),
            "poa_status": row.get("poa_status", ""),
            "reminders": _norm_json(row.get("reminders"), []),
            "pending_actions": _norm_json(row.get("pending_actions"), []),
            "last_error": row.get("last_error", ""),
            "trace_id": row.get("trace_id") or f"trace_{student_id}_{datetime.now().isoformat()}",
            "chat_id": request.chat_id,
            "metadata": request.metadata or {},
            "current_user_message": request.text or "",
            "last_message": last_assistant_message,
            "message_history": existing_message_history,
            "summary": row.get("summary", ""),
            "is_hr": True if request.role == "hr" else False,
        }

        state = _push_history(state, "user", request.text or "")

        result = app.invoke(state) # LangGraph compiled app

        return result.get("last_message") or "Принято."

    except Exception as e:
        logging.exception(f"[ContractAgent] Error in response(): {e}")
        return f"Contract Agent error: {e}"

def verify_passport(state):
    """
    Узел вызывает vision.passport_verification и сохраняет результат.
    """
    student_id = state.get("candidate_id")
    hr_id = state.get("hr_id")
    passport_imgs = state.get("passport_imgs", [])
    collected_fields = state.get("collected_fields", {})
    logging.info(f"Starting passport verification for student {student_id}")

    if not (student_id and passport_imgs):
        state["last_error"] = "missing_passport_data"
        logging.error(f"Missing passport image or student_id in state")
        return state

    gdrive_url = passport_imgs[0] if passport_imgs else None
    if not gdrive_url:
        state["last_error"] = "no_passport_file"
        return state

    try:
        result = vision.passport_verification(gdrive_url, collected_fields)
        logging.info(f"Passport verification result: {result}")
        if not result or "status" not in result:
            raise ValueError("Invalid passport verification result")
        if result != "verified":
            notify_hr(student_id, hr_id, result["diffs"])

        db.write_event(
            student_id,
            "contract",
            "passport_verification",
            {
                "status": result.get("status"),
                "confidence": result.get("confidence"),
                "match_ratio": result.get("match_ratio"),
                "diffs": result.get("diffs"),
                "timestamp": datetime.now().isoformat(),
            },
        )
        sheets_adapter.update_student_data(
            student_id=student_id, 
            field_name="verification_status", 
            new_value=result.get("status", None), 
            sheet_name="Contract"
            )
        state["verification_status"] = result.get("status")

    except Exception as e:
        logging.exception(f"Passport verification failed: {e}")
        state["verification_status"] = {"status": "error"}
        state["last_error"] = "passport_verification_failed"

    return state

def check_signature(state):
    """
    Проверяет наличие подписи на документе (контракте или соглашении)
    с помощью vision.has_signature().
    """
    student_id = state.get("candidate_id")
    pdf_urls = state.get("contract_pdf_urls")
    is_service_agreement = state.get("is_service_agreement", False)
    signature_status = state.get("signature_status") or {"dpa_sign": False, "sa_sign": False}
    if not pdf_urls:
        logging.error("Missing contract data")
        state["last_error"] = "missing_contract_data"
        return state
    pdf_url = pdf_urls.get("pdf_url_service") if is_service_agreement else pdf_urls.get("pdf_url_dpa")
    if not pdf_url:
        logging.error("Missing contract data")
        state["last_error"] = "missing_contract_data"
        return state

    if not (student_id and pdf_url):
        logging.error("Missing PDF URL or student_id in state")
        state["last_error"] = "missing_contract_data"
        return state

    try:
        logging.info(f"Checking signature for student {student_id}, file={pdf_url}")

        result = vision.has_signature(pdf_url, 0.7, is_service_agreement)

        present = result.get("present", False)
        score = result.get("score", 0.0)
        logging.info(f"Signature present={present}, score={score:.2f}")

        contract_type = "service_agreement" if is_service_agreement else "data_processing_agreement"
        db.write_event(
            student_id,
            "contract",
            "signature_check",
            {
                "file_url": pdf_url,
                "present": present,
                "score": score,
                "contract_type": contract_type,
                "timestamp": datetime.now().isoformat(),
            },
        )
        if is_service_agreement:
            signature_status["sa_sign"] = present
        else:
            signature_status["dpa_sign"] = present
        sheets_adapter.update_student_data(
            student_id=student_id,
            field_name="signature_status",
            new_value=signature_status,
            sheet_name="Contract"
        )
        state["signature_status"] = signature_status

        if not present or score < 0.7:
            state.setdefault("pending_actions", []).append("manual_signature_check")
            state["last_error"] = "signature_low_confidence"

    except Exception as e:
        logging.exception(f"Unexpected error during signature check: {e}")
        state["signature_status"] = False
        state["last_error"] = "signature_check_failed"
        state.setdefault("pending_actions", []).append("manual_signature_check")

    return state

def send_contract(state):
    """Отправляет PDF контракт кандидату и фиксирует событие."""
    student_id = state.get("candidate_id")
    chat_id = state.get("chat_id")
    pdf_urls = state.get("contract_pdf_urls")

    payload_json = json.dumps(pdf_urls, ensure_ascii=False, sort_keys=True)
    hash_val = sha256(payload_json.encode("utf-8")).hexdigest()

    if not (student_id and chat_id and pdf_urls):
        logging.error("Missing required fields in state for send_contract")
        state["last_error"] = "error_missing_fields"
        return state

    try:
        with db.con as con:
            exists = con.execute(
                "SELECT 1 FROM events WHERE student_id=? AND action='contract_sent' AND hash=?",
                [student_id, hash_val]
            ).fetchone()
        if exists:
            logging.info(f"Contracts already sent for student {student_id}")
            return state
    except Exception as e:
        logging.exception("Error while checking idempotency in DB: %s", e)

    # --- скачиваем PDF и формируем список кортежей ---
    try:
        logging.info(f"Downloading contract PDFs for student {student_id}: {pdf_urls}")

        files_to_send = []
        if pdf_urls.get("pdf_url_dpa"):
            pdf_bytes_dpa = drive.download_file_from_drive(pdf_urls["pdf_url_dpa"])
            files_to_send.append(("Data_Processing_Agreement.pdf", pdf_bytes_dpa))
        if pdf_urls.get("pdf_url_service"):
            pdf_bytes_sa = drive.download_file_from_drive(pdf_urls["pdf_url_service"])
            files_to_send.append(("Service_Agreement.pdf", pdf_bytes_sa))

        if not files_to_send:
            logging.error("No PDF files available for sending")
            state["last_error"] = "missing_contract_files"
            return state

        logging.info(f"Sending {len(files_to_send)} document(s) to chat {chat_id}")
        success = send_documents(chat_id, files_to_send)

        if not success:
            state["last_error"] = "telegram_send_failed"
            return state

    except Exception as e:
        logging.exception(f"Failed to send contract to chat_id={chat_id}: {e}")
        state["last_error"] = "contract_send_failed"
        return state

    try:
        db.write_event(
            student_id,
            "contract",
            "contracts_sent",
            {
                "pdf_urls": pdf_urls,
                "sent_ts": datetime.now().isoformat(),
                "hash": hash_val,
            },
        )
    except Exception as e:
        logging.exception(f"Failed to write 'contracts_sent' event: {e}")

    return state

def draft_contract_pdf(state):
    student_id = state["candidate_id"]
    collected = state.get("collected_fields", {})
    offer = state.get("offer_params", {})

    if not student_id:
        logging.error("Missing required fields in state for draft_contract_pdf")
        state["last_error"] = "error_missing_fields"
        return state

    payload = {**collected, **offer}
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    hash_val = sha256(payload_json.encode("utf-8")).hexdigest()

    cur = db.con.cursor()
    cur.execute(
        "SELECT payload_json FROM events WHERE student_id=? AND action='contracts_drafted' AND hash=?",
        [student_id, hash_val],
    )
    existing = cur.fetchone()
    cur.close()

    if existing:
        logging.info(f"Contract already exists for student {student_id}")
        existing_payload = json.loads(existing[0])
        state["contract_pdf_urls"] = existing_payload["pdf_urls"]
        return state

    try:
        pdf_urls = render.render_pdf(collected, offer)
        logging.info(f"Generated contract for {student_id}: {pdf_urls}")

        pdf_url_dpa = pdf_urls.get("pdf_url_dpa")
        pdf_url_service = pdf_urls.get("pdf_url_service")
        if not pdf_url_dpa or not pdf_url_service:
            logging.error(f"Missing PDF URLs after rendering for student {student_id}")
            state["last_error"] = "missing_pdf_in_render"
            return state

    except Exception as e:
        logging.exception(f"Failed to render contract PDF for student {student_id}: {e}")
        state["last_error"] = "contract_render_failed"
        return state

    for kind, key in [("dpa_pdf", "pdf_url_dpa"), ("service_pdf", "pdf_url_service")]:
        url = pdf_urls.get(key)
        if url:
            try:
                db.upsert_document(
                    doc_id=f"{kind}_{student_id}",
                    student_id=student_id,
                    kind=kind,
                    url=url,
                    version=1,
                )
            except Exception as e:
                logging.exception(f"Failed to upsert document {kind} for student {student_id}: {e}")
        else:
            logging.error(f"Missing {key} in pdf_urls for student {student_id}")

    try:
        db.write_event(
            student_id,
            "contract",
            "contracts_drafted",
            {
                "payload": payload, 
                "pdf_urls": pdf_urls, 
                "hash": hash_val,
                "timestamp": datetime.now().isoformat()
            },
        )
    except Exception as e:
        logging.exception(f"Failed to write event for student {student_id}: {e}")

    sheets_adapter.update_student_data(
            student_id=student_id,
            field_name="contract_pdf_urls",
            new_value=pdf_urls,
            sheet_name="Contract"
        )
    state["contract_pdf_urls"] = pdf_urls
    return state

def ask_hr_offer_params(state: ContractAgentState) -> ContractAgentState:
    hr_id = state.get("hr_id")
    student_id = state.get("candidate_id")
    candidate_name = sheets_adapter.get_student_data(student_id=student_id).get("name")
    
    if not (hr_id and student_id):
        logging.error("Missing required fields in state for get_hr_offer_params")
        state["last_error"] = "error_missing_id"
        return state

    messages = [
        {"role": "system", "content": f"Вы - помощник, который просит HR предоставить параметры оффера. Запросите следующие параметры для кандидата {candidate_name}: зарплата, ставка, должность, дата старта."}
    ]
    llm_response = llm.chat(
        messages=messages,
        model="gpt-4o-mini",
        temperature=0.7,
    )
    message_hr = llm_response.content
    message_id = send_markdown_safe(chat_id=hr_id, text=message_hr)

    db.write_event(
        student_id=student_id,
        agent="contract",
        action="ask_hr_offer_params",
        payload={
            "hr_id": hr_id,
            "student_id": student_id,
            "message_id": message_id,
            "timestamp": datetime.now().isoformat(),
        },
    )

    sheets_adapter.append_to_master_log([{
        "ts": datetime.now().isoformat(),
        "actor": "agent:contract",
        "user_telegram_id": int(hr_id),
        "action": "ask_hr_offer_params",
        "details": json.dumps({"message": message_hr}, ensure_ascii=False)
    }])

    message = f"Отправил запрос на параметры оффера HR. Жду ответа..."
    state = _push_history(state, "assistant", message, action="ask_hr_offer_params")
    return {**state, "last_message": message}

def escape_fstring_text(text: str) -> str:
    return text.replace("%", "%%")

def process_hr_offer_params(state: ContractAgentState):
    """
    Обрабатывает текст HR, извлекает offer_params (position, start_date, salary),
    валидирует и либо двигает процесс дальше, либо запрашивает уточнения.
    """

    student_id = state.get("candidate_id")
    hr_id = state.get("hr_id")
    current_user_message = state.get("current_user_message", "").strip()
    old_params = state.get("offer_params")

    extraction_prompt = f"""
    Ты - помощник HR, который помогает с оформлением оффера.

    Нужно выделить строго три поля:
    - position: текстовая должность или null
    - start_date: дата старта в формате YYYY-MM-DD или null
    - salary: число (ставка) или null

    Если данных не хватает, проверь, имеются ли они уже: {old_params}
    Объедини полученные данные и старые данные.

    Верни строго JSON без комментариев:
    {{
        "position": ...,
        "start_date": ...,
        "salary": ...
    }}
    """

    llm_response = llm.chat(
        messages=_build_llm_messages(state, current_user_message),
        system=extraction_prompt,
        model="gpt-4o-mini",
    )
    raw_json = llm_response.content
    parsed = _clean_llm_json(raw_json)

    old = old_params or {}

    combined = _norm_json({
        "position": parsed["position"] if not _empty(parsed["position"]) else old.get("position"),
        "start_date": parsed["start_date"] if not _empty(parsed["start_date"]) else old.get("start_date"),
        "salary": parsed["salary"] if not _empty(parsed["salary"]) else old.get("salary"),
    },
    {"unknown": "unknown"})

    logging.info(f"{combined}")
    state["offer_params"] = combined

    sheets_adapter.update_student_data(
        student_id=student_id, 
        field_name="offer_params", 
        new_value=combined, 
        sheet_name="Contract"
        )

    missing = [k for k, v in combined.items() if v in (None, "", 0)]

    if not missing:
        state["offer_params"] = combined

        # sheets_adapter.update_student_data(
        #     student_id=student_id, 
        #     field_name="offer_params", 
        #     new_value=combined, 
        #     sheet_name="Contract"
        #     )

        sheets_adapter.append_to_master_log([{
            "ts": datetime.now().isoformat(),
            "actor": "agent:contract",
            "user_telegram_id": int(hr_id),
            "action": "offer_params_set",
            "details": json.dumps(combined, ensure_ascii=False)
        }])

        db.write_event(
            student_id=student_id,
            agent="contract",
            action="offer_params_set",
            payload={
                "position": combined.get("position"),
                "start_date": combined.get("start_date"),
                "salary": combined.get("salary"),
                "timestamp": datetime.now().isoformat(),
            },
        )

        logging.info(f"[offer] Finalized offer params for student {student_id}: {combined}")
        return state

    missing_text = ", ".join(missing)

    clar_prompt = f"""
    У нас есть такие данные оффера:
    {combined}

    Не хватает: {missing_text}

    Напиши очень короткое, вежливое сообщение HR на русском,
    попроси недостающие данные. Не используй markdown.
    """

    clar_msg = llm.chat(
        messages=_build_llm_messages(state, current_user_message),
        system=clar_prompt,
        model="gpt-4o-mini",
        temperature=0.7,
    ).content

    send_markdown_safe(chat_id=hr_id, text=clar_msg)

    return state

workflow = StateGraph(ContractAgentState)

# workflow.add_node("ask_hr_offer_params", ask_hr_offer_params)
workflow.add_node("process_hr_offer_params", process_hr_offer_params)
workflow.set_entry_point("process_hr_offer_params")
workflow.add_edge("process_hr_offer_params", END)

app = workflow.compile()