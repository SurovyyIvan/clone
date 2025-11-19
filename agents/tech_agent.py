from typing import TypedDict, Optional, List, Dict, Any # Добавлено Any
from adapters.sheetsAdapter import SheetsAdapter
from dependencies import get_sheets
from langgraph.graph import StateGraph, END
import re
from reqs import OrchestratorRequest
from datetime import datetime
from .utils.message_history import _push_history, escape_markdown_v2 # Import the new helper
from .utils_parsing import extract_code_link, is_valid_doc, is_valid_github_link # Добавлено is_valid_github_link
import os # Добавлено для работы с переменными окружения
import json # Добавлено для работы с JSON
from llm.providers.openai_client import llm # Import the llm client
from settings import settings # Import settings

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

class TechAgentState(TypedDict):
    candidate_id: str
    chat_id: int # Добавлено
    current_user_message: str # Добавлено: текущее сообщение от пользователя
    task_link: Optional[str] # Изменено
    answer_link: Optional[str]
    score:  Optional[int]
    last_message: Optional[str] # Restored
    message_history: List[Dict[str, str]] # Краткосрочная память: последние 3-4 сообщения с ролями
    metadata: Dict[str, Any] # Добавлено для проброса метаданных (trace_id, user_id)
    summary: Optional[str]

def response(request: OrchestratorRequest) -> str:
    candidate_id_str = str(request.user_id)
    
    student_data = sheets_adapter.get_student_by_id([int(candidate_id_str)])
    
    existing_message_history = student_data.get("interns", [{}])[0].get("message_history") 
    if existing_message_history:
        try:
            existing_message_history = json.loads(existing_message_history)
        except (json.JSONDecodeError, TypeError):
            existing_message_history = []
    else:
        existing_message_history = []

    last_assistant_message = None
    for msg in reversed(existing_message_history):
        if msg.get('role') == 'assistant':
            last_assistant_message = msg.get('message') # Changed from 'content' back to 'message'
            break

    row = (student_data.get("interns", [{}]) or [{}])[0] if student_data else {}

    initial_state = {
        "candidate_id": candidate_id_str,
        "chat_id": request.chat_id,
        "current_user_message": request.text or "",
        "task_link": settings.TECH_TASK_URL, # Получаем ссылку на тех задание из переменных окружения
        "answer_link": _norm_str(row.get("Answer_Link")), # Предполагаем, что есть поле Answer_Link
        "score": _norm_str(row.get("Score")), # Предполагаем, что есть поле Score
        "last_message": last_assistant_message,            
        "message_history": existing_message_history,        
        "metadata": request.metadata or {}, # Initialize metadata
        "summary": _norm_str(row.get("summary")),
    }

    initial_state = _push_history(initial_state, "user", request.text or "")
    
    result = app.invoke(initial_state) # LangGraph compiled app

    # After the LangGraph invocation, save the updated message history back to the sheets_adapter
    updated_message_history = result.get("message_history", [])
    sheets_adapter.update_student_field(
        items=[{"id": int(candidate_id_str), "field": "message_history", "new_value": json.dumps(updated_message_history, ensure_ascii=False)}]
    )

    return result.get("last_message") or "Принято"

def _build_llm_messages(state: TechAgentState, current_user_message: str, extra_user_content: Optional[str] = None) -> List[Dict[str, str]]:
    return llm.build_messages(state, current_user_message, extra_user_content)


def collect_answer(state: TechAgentState) -> TechAgentState:
    candidate_id = state['candidate_id']
    current_user_message = state['current_user_message']
    
    answer_link = None
    extracted_link = extract_code_link(current_user_message)
    if extracted_link and is_valid_github_link(extracted_link):
        answer_link = extracted_link
    
    # Log the received answer link
    if answer_link:
        sheets_adapter.append_to_master_log([{
            "ts": datetime.now().isoformat(),
            "actor": "agent:tech",
            "user_telegram_id": int(candidate_id),
            "action": "answer_received",
            "details": json.dumps({"answer_link": answer_link}, ensure_ascii=False)
        }])
        sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "Answer_Link", "new_value": answer_link}])
    else:
        sheets_adapter.append_to_master_log([{
            "ts": datetime.now().isoformat(),
            "actor": "agent:tech",
            "user_telegram_id": int(candidate_id),
            "action": "answer_received_invalid",
            "details": json.dumps({"message": current_user_message}, ensure_ascii=False)
        }])

    return {**state, "answer_link": answer_link}

def score_submission(state: TechAgentState) -> TechAgentState:
    candidate_id = state['candidate_id']
    answer_link = state.get('answer_link')
    current_user_message = state['current_user_message']

    score = 0
    if answer_link and is_valid_github_link(answer_link) and len(current_user_message) > 10:
        score = 1
    
    sheets_adapter.append_to_master_log([{
        "ts": datetime.now().isoformat(),
        "actor": "agent:tech",
        "user_telegram_id": int(candidate_id),
        "action": "submission_scored",
        "details": json.dumps({"answer_link": answer_link, "score": score}, ensure_ascii=False)
    }])

    return {**state, "score": score}

def finish_and_log(state: TechAgentState) -> TechAgentState:
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    score = state.get('score')
    answer_link = state.get('answer_link')

    sheets_adapter.update_student_field(items=[{"id": int(candidate_id), "field": "Stage", "new_value": "candidate_scored"}])
    
    sheets_adapter.append_to_master_log([{
        "ts": datetime.now().isoformat(),
        "actor": "agent:tech",
        "user_telegram_id": int(candidate_id),
        "action": "tech_scored",
        "details": json.dumps({"answer_link": answer_link, "score": score}, ensure_ascii=False)
    }])

    llm_response = llm.chat(
        messages=_build_llm_messages(state, "", extra_user_content=(
            f"Результат пользователя за тестовое задание: {score}. Теперь нужно сообщить, что мы свяжемся в ближайшее время. Отвечать нужно кратко, одним предложением, используя переданный результат."
        )),
        system=(
            f"Вы - помощник, который сообщает пользователю результат за тестовое задание: {score} (значит, что оно успешно получено) и что с ним свяжутся в ближайшее время. Отвечать нужно кратко, одним предложением."
        ),
        model="gpt-4o-mini",
        temperature=0.7,
        metadata=state["metadata"],
    )
    message = llm_response.content
    state = _push_history(state, "assistant", message)
    return {**state, "last_message": message}

def invalid_link_retry(state: TechAgentState) -> TechAgentState:
    candidate_id = state['candidate_id']
    chat_id = state['chat_id']
    current_user_message = state['current_user_message']

    llm_response = llm.chat(
        messages=_build_llm_messages(state, current_user_message),
        system="Вы - помощник, который просит пользователя предоставить рабочую GitHub-ссылку на код. Примеры: https://github.com/org/repo, https://github.com/org/repo/blob/main/solution.py, https://gist.github.com/user/<id>. Уточните, что Drive/Dropbox/скриншоты не подойдут. Отвечать нужно кратко, одним предложением.",
        model="gpt-4o-mini",
        temperature=0.7,
        metadata=state["metadata"],
    )
    message = llm_response.content

    sheets_adapter.append_to_master_log([{
        "ts": datetime.now().isoformat(),
        "actor": "agent:tech",
        "user_telegram_id": int(candidate_id),
        "action": "invalid_link_prompt",
        "details": json.dumps({"message": message}, ensure_ascii=False)
    }])

    state = _push_history(state, "assistant", message)
    return {**state, "last_message": message, "answer_link": None, "score": None} # Reset

# Remove the route function.


# Build the LangGraph
workflow = StateGraph(TechAgentState)

# Add nodes
workflow.add_node("collect_answer", collect_answer)
workflow.add_node("score_submission", score_submission)
workflow.add_node("finish_and_log", finish_and_log)
workflow.add_node("invalid_link_retry", invalid_link_retry)

# Set entry point to collect_answer (assumes initial state has current_user_message)
workflow.set_entry_point("collect_answer")

# Direct edges
workflow.add_edge("collect_answer", "score_submission")

# Conditional after score_submission
workflow.add_conditional_edges(
    "score_submission",
    lambda state: "finish_and_log" if state.get('score') == 1 else "invalid_link_retry",
    {
        "finish_and_log": "finish_and_log",
        "invalid_link_retry": "invalid_link_retry"
    }
)

workflow.add_edge("invalid_link_retry", END)
workflow.add_edge("finish_and_log", END)

app = workflow.compile()

