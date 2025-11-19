from typing import TypedDict, Optional, List, Dict, Any
# from adapters.sheetsAdapter import SheetsAdapter
from dependencies import get_sheets
#from telegram_module import send_telegram_message
from langgraph.graph import StateGraph, END
import re # Добавлено для работы с регулярными выражениями
from reqs import OrchestratorRequest
from datetime import datetime
from .utils.message_history import _push_history # Import the new helper

from telemetry.node_tracer import trace_node
from .utils_parsing import extract_code_link, is_valid_doc, extract_cv_link, extract_linkedin_link # Добавлено
from llm.providers.openai_client import llm # Import the llm client
from settings import settings # Import settings
import json # Добавлено для работы с JSON

sheets_adapter = get_sheets() # Initialize SheetsAdapter instance

# --- НОРМАЛИЗАЦИЯ ДАННЫХ ИЗ SHEETS ---
def _norm_str(v):
    # Превращаем "", " ", "None", "null" -> None, остальное оставляем как есть
    if v is None:
        return None
    if isinstance(v, str) and v.strip() in ("", "none", "null"):
        return None
    return v

def _norm_bool(v):
    # Поддержка TRUE/FALSE, "true"/"false", "yes"/"no", "да"/"нет", 1/0, пусто -> None/True/False
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("true", "yes", "y", "да", "1"):
        return True
    if s in ("false", "no", "n", "нет", "0"):
        return False
    return None

class IntroAgentState(TypedDict):
    candidate_id: str
    chat_id: int # Добавлено
    current_user_message: str # Добавлено: текущее сообщение от пользователя
    cv_link: Optional[str]
    linkedin_link: Optional[str]
    is_ready_for_task: Optional[bool]
    last_message: Optional[str] # Restored
    message_history: List[Dict[str, str]] # Краткосрочная память: последние 3-4 сообщения с ролями
    metadata: Dict[str, Any] # Добавлено для проброса метаданных (trace_id, user_id)
    summary: Optional[str]
    last_action: Optional[str]

@trace_node(
        'response',
        'Intro Agent',
        'Get existing student data'
)
def response(request: OrchestratorRequest) -> str:
    candidate_id_str = str(request.user_id)
    
    # Get existing student data to maintain state
    student_data = sheets_adapter.get_student_by_id([int(candidate_id_str)])
    
    # Get existing message history and last assistant message from student data
    existing_message_history = student_data.get("interns", [{}])[0].get("message_history") 
    if existing_message_history: # Parse JSON string back to list if it exists
        try:
            import json # Import json inside the function if it's not already at the top
            existing_message_history = json.loads(existing_message_history)
        except (json.JSONDecodeError, TypeError):
            existing_message_history = []
    else:
        existing_message_history = []

    last_assistant_message = None
    for msg in reversed(existing_message_history):
        if msg.get('role') == 'assistant':
            last_assistant_message = msg.get('message')
            break

    # Берём первую строку студента; если нет — пустой dict
    row = (student_data.get("interns", [{}]) or [{}])[0] if student_data else {}

    initial_state = {
        "candidate_id": candidate_id_str,
        "chat_id": request.chat_id,
        "current_user_message": request.text or "",
        "cv_link": _norm_str(row.get("CV_Link")),
        "linkedin_link": _norm_str(row.get("LinkedIn_Link")),
        "is_ready_for_task": _norm_bool(row.get("Is_Ready_For_Task")),
        "last_message": last_assistant_message,            # из истории
        "message_history": existing_message_history,        # восстановленная история
        "metadata": request.metadata or {}, # Initialize metadata
        "summary": _norm_str(row.get("summary")),
        "last_action": None,
    }

    # Push the current user message to history before invoking the app for proper routing
    initial_state = _push_history(initial_state, "user", request.text or "")
    
    print(f"[IntroAgent.response] Invoking LangGraph app with initial state. Candidate: {candidate_id_str}")
    result = app.invoke(initial_state)
    print(f"[IntroAgent.response] LangGraph app invoked. Result last_message: {result.get('last_message')}")
    return result.get("last_message") or "Принято"

@trace_node(
        'send_intro_message',
        'Intro Agent',
        'Send intro message'
        )
def send_intro_message(state: IntroAgentState) -> IntroAgentState:
    print(f"[IntroAgent.send_intro_message] Entering. Candidate: {state['candidate_id']}")
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    current_user_message = state['current_user_message']

    student_data = sheets_adapter.get_student_by_id([int(candidate_id)])
    if not student_data:
        raise ValueError(f"Кандидат с ID {candidate_id} не найден.")
    
    # sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "Stage", "new_value": "intro_started"}])
    # это не нужно

    # Use LLM to generate a response (even if it's pre-defined, we route it through LLM client for consistency and logging)
    print(f"[IntroAgent.send_intro_message] Calling LLM.chat for intro message. Candidate: {candidate_id}")
    try:
        llm_response = llm.chat(
            messages=_build_llm_messages(state, current_user_message),
            system="Вы - помощник, который просит резюме и ссылку на LinkedIn. Ваша цель - получить эту информацию от пользователя.",
            model="gpt-4o-mini",
            temperature=0.7,
            metadata=state["metadata"],
        )
        message = llm_response.content
        print(f"[IntroAgent.send_intro_message] LLM.chat returned. Message content: {message}. Candidate: {candidate_id}")
    except Exception as e:
        error_message = f"Error calling LLM: {e}"
        print(f"[IntroAgent.send_intro_message] {error_message}")
        sheets_adapter.append_to_master_log([{
            "ts": datetime.now().isoformat(),
            "actor": "agent:intro",
            "user_telegram_id": int(candidate_id),
            "action": "llm_call_error",
            "details": error_message
        }])
        message = "Извините, произошла ошибка при обработке вашего запроса. Пожалуйста, попробуйте еще раз." # Fallback message

    sheets_adapter.append_to_master_log([{
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "intro_started",
        "details": f"Intro started for candidate {candidate_id}"
    }])
    
    state = _push_history(state, "assistant", message, action="send_intro")
    state["last_action"] = "send_intro"

    print(f"[IntroAgent.send_intro_message] Returning state. Candidate: {candidate_id}")
    return {**state, "last_message": message}

@trace_node(
        'log_candidate_data',
        'Intro Agent',
        'Log candidate data'
            )
def log_candidate_data(state: IntroAgentState) -> IntroAgentState:
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    current_user_message = state['current_user_message']
    cv_link = state.get('cv_link')
    linkedin_link = state.get('linkedin_link')
    
    print(f"[log_candidate_data] Entering with user_msg: {current_user_message}, initial CV: {cv_link}, initial LI: {linkedin_link}")

    # Log the incoming user message first
    
    # For CV
    if not cv_link:
        cv_link = extract_cv_link(current_user_message)
        if cv_link:
            sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "CV_Link", "new_value": cv_link}])
            sheets_adapter.append_to_master_log([
                {
                    "ts": datetime.now().isoformat(),
                    "actor": "agent:intro",
                    "user_telegram_id": int(candidate_id),
                    "action": "cv_received",
                    "details": f"CV received (value: {cv_link})"
                }
            ])
            print(f"Ссылка на резюме получена для кандидата {candidate_id}: {cv_link}")
    
    # For LinkedIn
    if not linkedin_link:
        linkedin_link = extract_linkedin_link(current_user_message)
        if linkedin_link:
            sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "LinkedIn_Link", "new_value": linkedin_link}])
            sheets_adapter.append_to_master_log([
                {
                    "ts": datetime.now().isoformat(),
                    "actor": "agent:intro",
                    "user_telegram_id": int(candidate_id),
                    "action": "li_received",
                    "details": f"LinkedIn received (value: {linkedin_link})"
                }
            ])
            print(f"Ссылка на LinkedIn получена для кандидата {candidate_id}: {linkedin_link}")
    
    # Если CV все еще отсутствует, запросить его
    print(f"[log_candidate_data] CV_Link before return: {cv_link}")
    if not cv_link:
        # If CV is still missing after processing the current message,
        # we don't send a message here. The router will handle asking for it.
        pass # The router will decide the next message based on the state
    
    # If after ask_linkedin_optional and user skipped
    if state.get('last_action') == "ask_linkedin_optional" and any(word in current_user_message.lower() for word in ["нет", "no", "пропустить", "не хочу"]):
        linkedin_link = "skipped_by_user"
        sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "LinkedIn_Link", "new_value": linkedin_link}])
        sheets_adapter.append_to_master_log([
            {
                "ts": datetime.now().isoformat(),
                "actor": "agent:intro",
                "user_telegram_id": int(candidate_id),
                "action": "linkedin_skipped",
                "details": f"Candidate {candidate_id} skipped LinkedIn."
            }
        ])

    state["last_action"] = "log_candidate_data"
    return {**state, "cv_link": cv_link, "linkedin_link": linkedin_link}

@trace_node(
        '_build_llm_messages',
        'IntroAgent',
        'Push message history to the state'
        )
def _build_llm_messages(state: IntroAgentState, current_user_message: str, extra_user_content: Optional[str] = None) -> List[Dict[str, str]]:
    return llm.build_messages(state, current_user_message, extra_user_content)


@trace_node(
        'ask_ready_for_task',
        'IntroAgent',
        'Ask the candidate if they are ready for the task'
        )
def ask_ready_for_task(state: IntroAgentState) -> IntroAgentState:
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    current_user_message = state['current_user_message']
    cv_link = state.get('cv_link')
    linkedin_link = state.get('linkedin_link')

    # Log the incoming user message first
    # Removed: state = _push_history(state, "user", current_user_message)

    if not cv_link:
        llm_response = llm.chat(
            messages=_build_llm_messages(state, current_user_message),
            system="Вы - помощник, который запросил резюме и ссылку на LinkedIn, но получил только LinkedIn. Теперь вам нужно повторно запросить резюме, вежливо и настойчиво. Если пользователь прислал что-то помимо CV, вы должны просить именно CV, а не что-либо другое.",
            model="gpt-4o-mini",
            temperature=0.7,
            metadata=state["metadata"],
        )
        message = llm_response.content
        # Removed: send_telegram_message(chat_id, message)
        state = _push_history(state, "assistant", message, action="ask_ready")
        state["last_action"] = "ask_ready"
        return state

    message_parts = [f"Я получил ваше резюме ({cv_link})."]
    if linkedin_link:
        message_parts.append(f"И ваш профиль LinkedIn ({linkedin_link}).")
    message_parts.append("Вы готовы получить тестовое задание? (да/нет)")

    message = " ".join(message_parts)
    
    llm_response = llm.chat(
        messages=_build_llm_messages(state, current_user_message),
        system="Вы - помощник, который получил резюме и LinkedIn пользователя. Теперь вам нужно спросить, готов ли пользователь получить тестовое задание. Отвечать нужно кратко, одним вопросом. Например: 'Вы готовы получить тестовое задание? (да/нет)'.",
        model="gpt-4o-mini",
        temperature=0.7,
        metadata=state["metadata"],
    )
    message = llm_response.content

    # Removed: send_telegram_message(chat_id, message)
    sheets_adapter.append_to_master_log([{ # Logging the action
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "asked_ready",
        "details": f"Asked candidate {candidate_id} if ready for task. CV: {cv_link}, LinkedIn: {linkedin_link}"
    }])
    print(f"Спросили кандидата {candidate_id}, готов ли он к заданию.")

    state = _push_history(state, "assistant", message, action="ask_ready")
    state["last_action"] = "ask_ready"
    return {**state, "last_message": message}

@trace_node(
        'ask_linkedin_optional',
        'IntroAgent',
        'Ask the candidate if they have a LinkedIn profile'
        )
def ask_linkedin_optional(state: IntroAgentState) -> IntroAgentState:
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    current_user_message = state['current_user_message']
    linkedin_link = state.get('linkedin_link')

    # Log the incoming user message first
    message = "" # Initialize message variable
    if not linkedin_link:
        llm_response = llm.chat(
            messages=_build_llm_messages(state, current_user_message),
            system="Вы - помощник, который получил резюме пользователя и теперь вежливо спрашивает о ссылке на LinkedIn, уточняя, что это необязательно. Отвечать нужно кратко, одним вопросом. Например: 'Если у вас есть профиль LinkedIn, пожалуйста, поделитесь им. Это необязательно, но будет плюсом.'.",
            model="gpt-4o-mini",
            temperature=0.7,
            metadata=state["metadata"],
        )
        message = llm_response.content
        # Removed: send_telegram_message(chat_id, message)
        sheets_adapter.append_to_master_log([{ # Logging the action
            "ts": datetime.now().isoformat(),
            "actor": "agent:intro",
            "user_telegram_id": int(candidate_id),
            "action": "asked_linkedin_optional",
            "details": f"Asked candidate {candidate_id} for optional LinkedIn. Current LinkedIn: {linkedin_link}"
        }])
        print(f"Спросили кандидата {candidate_id} про опциональный LinkedIn.")
    else:
        llm_response = llm.chat(
            messages=_build_llm_messages(state, current_user_message),
            system="Вы - помощник, который уже получил LinkedIn пользователя. Сообщите, что профиль LinkedIn уже был получен. Отвечать нужно кратко, одним предложением. Например: 'Ваш профиль LinkedIn уже был получен.'",
            model="gpt-4o-mini",
            temperature=0.7,
            metadata=state["metadata"],
        )
        message = llm_response.content # Default message if LinkedIn is already present
    
    state = _push_history(state, "assistant", message, action="ask_linkedin_optional")
    state["last_action"] = "ask_linkedin_optional"
    return {**state, "last_message": message}

@trace_node(
        'ask_for_confirmation',
        'IntroAgent',
        'Ask the candidate if they are ready for the task'
        )
def ask_for_confirmation(state: IntroAgentState) -> IntroAgentState:
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    current_user_message = state['current_user_message']

    # Log the incoming user message first
    # Removed: if current_user_message:
    # Removed:     state = _push_history(state, "user", current_user_message)

    llm_response = llm.chat(
        messages=_build_llm_messages(state, current_user_message),
        system="Вы - помощник, который задал вопрос о готовности к тестовому заданию, но не получил четкого ответа. Вам нужно вежливо попросить пользователя уточнить, готов ли он, ответив \"да\" или \"нет\". Отвечать нужно кратко, одним вопросом. Например: 'Пожалуйста, уточните, готовы ли вы получить тестовое задание, ответив \"да\" или \"нет\'.",
        model="gpt-4o-mini",
        temperature=0.7,
        metadata=state["metadata"],
    )
    message = llm_response.content
    # Removed: send_telegram_message(chat_id, message)
    sheets_adapter.append_to_master_log([{ # Logging the action
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "clarify_ready",
        "details": f"Asked candidate {candidate_id} to clarify readiness."
    }])
    print(f"Запрошено уточнение готовности к заданию для кандидата {candidate_id}.")
    state = _push_history(state, "assistant", message, action="ask_for_confirmation")
    state["last_action"] = "ask_for_confirmation"
    return {**state, "last_message": message}


@trace_node(
        'send_task_and_handover',
        'IntroAgent',
        'Send task and handover to technical interview'
        )
def send_task_and_handover(state: IntroAgentState) -> IntroAgentState:
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    current_user_message = state['current_user_message']
    task_link = settings.TECH_TASK_URL # Get the tech task URL

    print(f"Передача управления Техническому интервью для кандидата: {candidate_id}")

    # Обновить pipeline_stage в базе данных
    sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "Stage", "new_value": "candidate_tech_interview"}])
    sheets_adapter.append_to_master_log([{ # Logging the action
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "intro_completed",
        "details": f"Intro completed for candidate {candidate_id}"
    }])
    sheets_adapter.append_to_master_log([{ # Logging the action
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "handover_triggered",
        "details": f"Handover triggered for candidate {candidate_id} to technical interview."
    }])

    # Use LLM to generate the task message, similar to tech_agent's send_task
    llm_response = llm.chat(
        messages=_build_llm_messages(state, current_user_message, extra_user_content=(
            f"Пользователю отправлено тестовое задание: {task_link}. Теперь нужно попросить его выполнить задание и прислать ссылку на репозиторий с решением (GitHub/Gist). Отвечать нужно кратко, одним предложением, используя переданную ссылку на задание."
        )),
        system=(
            f"Вы - помощник, который сообщает пользователю ссылку на тестовое задание и просит выполнить его, а затем прислать ссылку на GitHub/Gist с решением. Отвечать нужно кратко, одним предложением, используя переданную ссылку на задание: {task_link}. [TECH_TASK_SENT_CONFIRMATION]"
        ),
        model="gpt-4o-mini",
        temperature=0.7,
        metadata=state["metadata"],
    )
    message = llm_response.content
#    message_with_confirmation = f"{message} [TECH_TASK_SENT_CONFIRMATION]" # Add confirmation tag

    sheets_adapter.append_to_master_log([{
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "tech_task_sent",
        "details": json.dumps({"task": task_link}, ensure_ascii=False)
    }])

    state = _push_history(state, "assistant", message, action="send_task_and_handover")
    state["last_action"] = "send_task_and_handover"
    return {**state, "last_message": message}

@trace_node(
        'route_first_response',
        'IntroAgent',
        'Route first response to candidate'
        )
def route_first_response(state: IntroAgentState) -> str:
    user_msg = (state.get('current_user_message') or '').lower()
    candidate_id = state['candidate_id']
    
    # Check for potential links first to route to logging
    if extract_cv_link(state['current_user_message']) or extract_linkedin_link(state['current_user_message']):
        return "log_candidate_data"
    
    cv_link = (state.get('cv_link') or "").strip()
    linkedin_link = (state.get('linkedin_link') or "").strip()
    is_ready_for_task = state.get('is_ready_for_task')
    last_action = state.get('last_action')

    has_cv = bool(cv_link)
    has_linkedin = bool(linkedin_link) and "skipped_by_user" not in linkedin_link

    # If user answered yes/no and we already have CV (and likely LinkedIn), treat it as readiness reply
    if has_cv and ("да" in user_msg or "yes" in user_msg):
        return "set_ready_for_task_yes"
    if has_cv and ("нет" in user_msg or "no" in user_msg):
        state["linkedin_link"] = "skipped_by_user"
        sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "LinkedIn_Link", "new_value": "skipped_by_user"}])
        return "ask_for_confirmation"

    # Handle responses after specific actions
    if last_action == "ask_ready":
        if "да" in user_msg or "yes" in user_msg:
            return "set_ready_for_task_yes"
        # любое иное ("нет" или невнятное) трактуем как "нет"
        return "set_ready_for_task_no"

    if last_action == "ask_for_confirmation":
        # Точно так же, как после ask_ready: всё, что не "да" — это "нет"
        if "да" in user_msg or "yes" in user_msg:
            return "set_ready_for_task_yes"
        return "set_ready_for_task_no"

    if last_action == "ask_linkedin_optional":
        if "нет" in user_msg or "no" in user_msg or "пропустить" in user_msg or "не хочу" in user_msg:
            return "log_candidate_data"  # Will set skipped_by_user in log_candidate_data
        elif "linkedin.com/in/" in user_msg:
            return "log_candidate_data"
        else:
            return "ask_linkedin_optional"

    if last_action == "ask_cv_if_linkedin_present":
        if cv_link:  # log_candidate_data already ran, check if CV was extracted
            return "route_after_data_logging"  # Proceed to next
        else:
            return "ask_cv_if_linkedin_present"

    if last_action == "send_intro":
        return "log_candidate_data"

    # General routing if no specific last_action or initial
    if is_ready_for_task is True:
        return "send_task_and_handover"
    if has_cv and has_linkedin:
        return "ask_ready"
    if has_cv and not has_linkedin:
        return "ask_linkedin_optional"
    if not has_cv and has_linkedin:
        return "ask_cv_if_linkedin_present"
    if not has_cv and not has_linkedin:
        return "send_intro"

    # Fallback for questions
    if any(q in user_msg for q in ["что", "как", "когда", "где", "кто", "почему", "?"]):
        return "handle_question"

    return "end"

# Adjust route_after_data_logging similarly, but since log_candidate_data is after WAIT, it might be absorbed into the main router.

def route_after_data_logging(state: IntroAgentState) -> str:
    has_cv = bool((state.get('cv_link') or "").strip())
    has_linkedin = bool((state.get('linkedin_link') or "").strip()) or "skipped_by_user" in (state.get('linkedin_link') or "")
    is_ready = state.get('is_ready_for_task')

    if is_ready is True:
        return "send_task_and_handover"
    if has_cv and has_linkedin and is_ready is None:
        return "ask_ready"
    if has_cv and not has_linkedin:
        return "ask_linkedin_optional"
    if not has_cv and has_linkedin:
        return "ask_cv_if_linkedin_present"
    if not has_cv and not has_linkedin:
        return "send_intro"
    return "end"


@trace_node(
        'set_ready_for_task_yes',
        'IntroAgent',
        'Set ready for task yes'
        )
def set_ready_for_task_yes(state: IntroAgentState) -> IntroAgentState:
    candidate_id = state['candidate_id']
    current_user_message = state['current_user_message']
    print(f"Кандидат {candidate_id} готов к заданию.")

    # Log the incoming user message
    sheets_adapter.append_to_master_log([{ # Logging the action
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "ready_for_task_yes",
        "details": "",
    }])
    sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "Is_Ready_For_Task", "new_value": True}]) # Persist is_ready_for_task

    # No LLM response or message pushing here, as send_task_and_handover will handle the message.
    return {**state, "is_ready_for_task": True}

@trace_node(
        'set_ready_for_task_no',
        'IntroAgent',
        'Set ready for task no'
        )
def set_ready_for_task_no(state: IntroAgentState) -> IntroAgentState:
    candidate_id = state['candidate_id']
    current_user_message = state['current_user_message']
    print(f"Кандидат {candidate_id} не готов к заданию.")

    # Log the incoming user message
    sheets_adapter.append_to_master_log([{ # Logging the action
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "ready_for_task_no",
        "details": "",
    }])
    sheets_adapter.append_to_master_log([{ # Logging the action
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "intro_declined",
        "details": "",
    }])
    sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "Is_Ready_For_Task", "new_value": False}]) # Persist is_ready_for_task

    llm_response = llm.chat(
        messages=_build_llm_messages(state, current_user_message),
        system="Вы - помощник, который зафиксировал неготовность пользователя к тестовому заданию. Вам нужно сообщить, что это нормально, но попросить пользователя дать знать, если он решится позже. Отвечать нужно кратко, одним предложением.",
        model="gpt-4o-mini",
        temperature=0.7,
        metadata=state["metadata"],
    )
    message = llm_response.content
    state = _push_history(state, "assistant", message, action="handle_question")
    state["last_action"] = "set_ready_for_task_no"
    return {**state, "is_ready_for_task": False, "last_message": message}

@trace_node(
        'handle_question',
        'IntroAgent',
        'Handle question'
        )
def handle_question(state: IntroAgentState) -> IntroAgentState:
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    current_user_message = state['current_user_message']

    # Log the incoming user message first
    llm_response = llm.chat(
        messages=_build_llm_messages(state, current_user_message),
        system="Вы - помощник, который не может ответить на общий вопрос на данном этапе. Вам нужно вежливо попросить пользователя предоставить резюме или сообщить о готовности к заданию. Отвечать нужно кратко, одним предложением.",
        model="gpt-4o-mini",
        temperature=0.7,
        metadata=state["metadata"],
    )
    message = llm_response.content
    # Removed: send_telegram_message(chat_id, message)
    
    state = _push_history(state, "assistant", message, action="ask_cv_if_linkedin_present")
    state["last_action"] = "handle_question"
    return {**state, "last_message": message}

@trace_node(
        'ask_cv',
        'IntroAgent',
        'Ask CV'
        )
def ask_cv_if_linkedin_present(state: IntroAgentState) -> IntroAgentState:
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    current_user_message = state['current_user_message']
    linkedin_link = state.get('linkedin_link')

    llm_response = llm.chat(
        messages=_build_llm_messages(state, current_user_message),
        system="Вы - помощник, который получил LinkedIn пользователя и теперь просит резюме. Отвечать нужно кратко, одним предложением. Например: 'Я получил ваш профиль LinkedIn. Теперь, пожалуйста, предоставьте свое резюме (файл PDF или DOCX, или ссылку).'.",
        model="gpt-4o-mini",
        temperature=0.7,
        metadata=state["metadata"],
    )
    message = llm_response.content
    
    sheets_adapter.append_to_master_log([{
        "ts": datetime.now().isoformat(),
        "actor": "agent:intro",
        "user_telegram_id": int(candidate_id),
        "action": "asked_cv_after_linkedin",
        "details": "",
    }])
    print(f"Кандидат {candidate_id} прислал LinkedIn, запрошено CV.")

    state = _push_history(state, "assistant", message, action="set_ready_for_task_no")
    state["last_action"] = "ask_cv_if_linkedin_present"
    return {**state, "last_message": message}

# Build the LangGraph
workflow = StateGraph(IntroAgentState)

# 1) Узлы-актеры: всегда END после сообщения
for name, fn in [
    ("send_intro", send_intro_message),
    ("log_candidate_data", log_candidate_data),
    ("ask_linkedin_optional", ask_linkedin_optional),
    ("ask_ready", ask_ready_for_task),
    ("ask_for_confirmation", ask_for_confirmation),
    ("set_ready_for_task_yes", set_ready_for_task_yes),
    ("set_ready_for_task_no", set_ready_for_task_no),
    ("handle_question", handle_question),
    ("send_task_and_handover", send_task_and_handover),
    ("ask_cv_if_linkedin_present", ask_cv_if_linkedin_present), # New node
]:
    workflow.add_node(name, fn)
    # ВАЖНО: говорящий узел завершает ход
    if name not in ("set_ready_for_task_yes", "set_ready_for_task_no", "send_task_and_handover", "log_candidate_data"):
        workflow.add_edge(name, END)

# set_ready_* переходы (они не говорят сами по себе — можно связать дальше)
workflow.add_edge("set_ready_for_task_yes", "send_task_and_handover")
workflow.add_edge("send_task_and_handover", END)
# после "нет" переходим на уточнение и ждём следующий ответ пользователя
workflow.add_edge("set_ready_for_task_no", "ask_for_confirmation")
# workflow.add_edge("ask_cv_if_linkedin_present", "log_candidate_data") # New edge: After asking for CV, try to log data

# 2) Тупой роутер-узел, возвращающий state как есть
def _router_passthrough(state: IntroAgentState) -> IntroAgentState:
    return state

workflow.add_node("router", _router_passthrough)
workflow.set_entry_point("router")

# 3) Функция маршрутизации, КОТОРАЯ ВОЗВРАЩАЕТ СТРОКОВЫЙ КЛЮЧ
# (ваша route_first_response — ок, только возвращайте ТОЛЬКО строки из mapping)
workflow.add_conditional_edges(
    "router",
    route_first_response,  # <- возвращает один из ключей ниже
    {
        "send_intro": "send_intro",
        "log_candidate_data": "log_candidate_data",
        "ask_linkedin_optional": "ask_linkedin_optional",
        "ask_ready": "ask_ready",
        "ask_for_confirmation": "ask_for_confirmation",
        "set_ready_for_task_yes": "set_ready_for_task_yes",
        "set_ready_for_task_no": "set_ready_for_task_no",
        "handle_question": "handle_question",
        "send_task_and_handover": "send_task_and_handover",
        "ask_cv_if_linkedin_present": "ask_cv_if_linkedin_present", # New route
        "end": END,
    },
)

workflow.add_conditional_edges(
    "log_candidate_data", # Новый роутер для обработки после логирования данных
    route_after_data_logging,  # <- возвращает один из ключей ниже
    {
        "send_intro": "send_intro",
        "ask_linkedin_optional": "ask_linkedin_optional",
        "ask_ready": "ask_ready",
        "send_task_and_handover": "send_task_and_handover",
        "ask_cv_if_linkedin_present": "ask_cv_if_linkedin_present", # New route
        "end": END,
    },
)

app = workflow.compile()
