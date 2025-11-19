import re
from typing import List, Dict, Optional

def escape_markdown_v2(text: str) -> str:
    specials = r'_*[]()~>#+-=|{}'  # без . ! и без ` — их обрабатываем отдельно

    def escape_outside(segment: str) -> str:
        # 1) сначала экранируем обратный слэш
        segment = segment.replace("\\", "\\\\")
        # 2) экранируем основные спецсимволы
        for ch in specials:
            segment = segment.replace(ch, "\\" + ch)
        # 3) экранируем одиночные бэктики вне код-спанов
        segment = segment.replace("`", "\\`")
        # 4) точка: экранируем только в шаблоне ".word" (не часть домена/числа)
        segment = re.sub(r'(?<!\w)\.(?=\w)', r'\\.', segment)
        # 5) восклицательный знак: экранируем, если дальше буква/цифра
        segment = re.sub(r'!(?=\w)', r'\\!', segment)
        return segment

    # режем по инлайн-коду, чтобы внутри не трогать содержимое
    parts = re.split(r'(`[^`]*`)', text)
    out = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) >= 2:
            # внутри код-спана не экранируем содержимое; только границы
            out.append("\\`" + p[1:-1] + "\\`")
        else:
            out.append(escape_outside(p))
    return "".join(out)

"""
def escape_markdown_v2(text: str) -> str:
    # Escape all characters that need to be escaped in Telegram MarkdownV2.
    # The order matters: escape backslashes first to prevent double-escaping other characters.
    text = text.replace("\\", "\\\\") # Escape backslashes first
    special_chars = r'_*[]()~`>#+-=|{}'
    for char in special_chars:
        text = text.replace(char, f'\\{char}')
    return text
"""

def _push_history(
    state: Dict,
    role: str,
    new_message: str,
    history_key: str = 'message_history',
    max_history_len: int = 6,
    action: Optional[str] = None,
) -> Dict:
    """
    Append a new message to short-term history with Telegram-safe escaping, persist to Sheets,
    enforce max 6 messages (up to 3 per role), and generate a rolling summary every 6 messages
    (3 user + 3 assistant). The summary is returned in state and should be used by agents when
    constructing LLM prompts.

    Returns: {**state, history_key: trimmed_history, summary: Optional[str]}
    """
    # Prepare inputs
    history: List[Dict[str, str]] = list(state.get(history_key, []))
    escaped_message = escape_markdown_v2(new_message)
    appended = {'role': role, 'message': escaped_message}
    if action is not None:
        appended['action'] = action
    history.append(appended)

    # Enforce up to 3 messages per role, keeping the most recent first, capped at 6 total
    kept: List[Dict[str, str]] = []
    per_role_counts = {"user": 0, "assistant": 0}
    for m in reversed(history):
        r = m.get('role')
        if r in per_role_counts and per_role_counts[r] < 3:
            kept.append(m)
            per_role_counts[r] += 1
        # Stop early if we've collected 3 per role
        if per_role_counts['user'] >= 3 and per_role_counts['assistant'] >= 3:
            break
    kept.reverse()

    # If total exceeds 6 due to other roles or noise, hard-cap to last 6
    if len(kept) > max_history_len:
        kept = kept[-max_history_len:]

    # Persist trimmed history to Sheets
    try:
        import json
        from dependencies import get_sheets
        sheets_adapter = get_sheets()
        candidate_id = int(state.get('candidate_id')) if state.get('candidate_id') is not None else None
        if candidate_id is not None:
            sheets_adapter.update_student_field(items=[{
                "id": candidate_id,
                "field": "message_history",
                "new_value": json.dumps(kept, ensure_ascii=False)
            }])
    except Exception as e:
        # Non-fatal: logging is avoided here to keep utils lean; agents may log outer errors
        pass

    # If the last three assistant messages come from the same action/node, flag needs_human
    try:
        if role == 'assistant' and action:
            # collect last three assistant actions from the trimmed window
            recent_assistant_actions = []
            for m in reversed(kept):
                if m.get('role') == 'assistant':
                    recent_assistant_actions.append(m.get('action'))
                if len(recent_assistant_actions) >= 3:
                    break
            if (
                len(recent_assistant_actions) == 3 and
                all(a is not None and a == recent_assistant_actions[0] for a in recent_assistant_actions)
            ):
                from dependencies import get_sheets
                sheets_adapter = get_sheets()
                candidate_id = int(state.get('candidate_id')) if state.get('candidate_id') is not None else None
                if candidate_id is not None:
                    sheets_adapter.update_student_field(items=[{
                        "id": candidate_id,
                        "field": "needs_human",
                        "new_value": True,
                    }])
    except Exception:
        # Silently ignore; best-effort safeguard only
        pass

    # Generate summary whenever the short-term window contains 6 messages
    # with at least 3 from each role (user/assistant). This does not rely on
    # a transient counter and will work across separate invocations.
    previous_summary: Optional[str] = state.get('summary')
    summary: Optional[str] = previous_summary
    if (
        per_role_counts.get('user', 0) >= 3 and
        per_role_counts.get('assistant', 0) >= 3 and
        len(kept) == 6
    ):
        try:
            # Build messages for summarization from the kept window
            summarization_messages = [{
                "role": m.get('role', 'user'),
                "content": m.get('message', '')
            } for m in kept]

            from llm.providers.openai_client import llm
            # Avoid response-cache collisions: do not pass trace_id for summarization
            summarization_metadata = dict(state.get('metadata') or {})
            summarization_metadata.pop('trace_id', None)

            llm_response = llm.chat(
                messages=summarization_messages,
                system=(
                    "Вы — помощник, который кратко резюмирует последние 6 сообщений (3 пользователя и 3 ассистента). "
                    "Сделайте нейтральное, сжатое резюме в 1–2 предложения, без обращений и лишних деталей."
                ),
                model="gpt-4o-mini",
                temperature=0.0,
                metadata=summarization_metadata,
            )
            # Store raw summary (no Telegram escaping) for LLM context
            summary = llm_response.content.strip()
        except Exception:
            # If summarization fails, keep previous summary if any
            pass

    # Persist summary to Sheets if it was generated/updated
    if summary and summary != previous_summary:
        try:
            from dependencies import get_sheets
            sheets_adapter = get_sheets()
            candidate_id = int(state.get('candidate_id')) if state.get('candidate_id') is not None else None
            if candidate_id is not None:
                sheets_adapter.update_student_field(items=[{
                    "id": candidate_id,
                    "field": "summary",
                    "new_value": summary
                }])
        except Exception:
            # Non-fatal persistence failure
            pass
    
    return {**state, history_key: kept, 'summary': summary}
