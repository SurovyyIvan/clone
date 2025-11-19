"""
Head Interview agent — финальная версия (обновлённая логика обработки фидбеков).
Изменения (кратко):
 - После получения фидбека от кандидата хэду отправляется сообщение о получении и отдельный prompt с просьбой дать фидбек.
 - Хэд отвечает отдельным сообщением: сначала head_feedback, затем отдельно решение (approve/reject), затем отдельно причина.
 - Логика в _process_head_flow обновлена для пошаговой интерактивной обработки и сохранения всех полей в таблице.
 - Улучшен поиск кандидата по id хэда (_find_candidate_by_head_id).

Все тексты — на русском. Функционал сохранения остался через sheets_adapter.
"""

from typing import Dict, Any, Optional
from reqs import OrchestratorRequest
from dependencies import get_sheets
from telegram_bot import send_markdown_safe
from scheduler import schedule_dynamic_reminder
from adapters.llm_adapter import generate_report_from_transcript as llm_generate_report
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import uuid
import logging

sheets_adapter = get_sheets()
logger = logging.getLogger(__name__)

# Optional APScheduler (scheduler.scheduler) handled by main.py lifecycle
try:
    from scheduler import scheduler as _aps_scheduler
except Exception:
    _aps_scheduler = None


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def safe_get_intern(student: Dict[str, Any]) -> Dict[str, Any]:
    return (student.get('interns') or [{}])[0]


def _log(actor: str, user_telegram_id: int, action: str, details: str = ""):
    try:
        sheets_adapter.append_to_master_log([{
            'ts': _now_utc().replace(microsecond=0).isoformat(),
            'actor': actor,
            'user_telegram_id': user_telegram_id,
            'action': action,
            'details': details
        }])
    except Exception:
        logger.exception("append_to_master_log failed")


# --------- time parsing & scheduling helpers ---------


def _parse_start_iso_to_utc(start_iso: str) -> datetime:
    if not start_iso or not isinstance(start_iso, str):
        raise ValueError("start_iso must be a non-empty ISO datetime string")
    try:
        dt = datetime.fromisoformat(start_iso)
    except Exception:
        try:
            dt = datetime.fromisoformat(start_iso.replace('Z', '+00:00'))
        except Exception as e:
            raise ValueError(f"Cannot parse start_iso: {start_iso}") from e

    if dt.tzinfo is None:
        try:
            dt = dt.replace(tzinfo=ZoneInfo("Europe/Paris"))
        except Exception:
            dt = dt.replace(tzinfo=timezone.utc)

    return dt.astimezone(timezone.utc)


def _schedule_message_at(candidate_id: int, chat_id: int, text: str, run_date: datetime) -> bool:
    try:
        if run_date.tzinfo is None:
            run_date = run_date.replace(tzinfo=timezone.utc)

        if _aps_scheduler:
            try:
                _aps_scheduler.add_job(func=send_markdown_safe, trigger='date', run_date=run_date, args=[chat_id, text])
                _log('head_interview_agent', candidate_id, 'scheduled_via_apscheduler', f'chat={chat_id}, run_date={run_date.isoformat()}')
                return True
            except Exception as e:
                _log('head_interview_agent', candidate_id, 'apscheduler_add_failed', str(e))
        # fallback to minutes-based scheduler
        delta = run_date - _now_utc()
        minutes = max(1, int(delta.total_seconds() // 60))
        try:
            schedule_dynamic_reminder(chat_id, text, minutes)
            _log('head_interview_agent', candidate_id, 'scheduled_via_fallback', f'chat={chat_id}, after_minutes={minutes}')
            return True
        except Exception as e:
            _log('head_interview_agent', candidate_id, 'fallback_schedule_failed', str(e))
            return False
    except Exception as e:
        _log('head_interview_agent', candidate_id, 'schedule_internal_error', str(e))
        return False


# --------- sheet summary & external stubs ---------

def get_full_candidate_summary_from_sheet(candidate_id: int) -> str:
    student = sheets_adapter.get_student_by_id([candidate_id])
    intern = safe_get_intern(student)
    lines = []
    stage = intern.get('stage')
    status = intern.get('status')
    if stage:
        lines.append(f"Этап: {stage}")
    if status:
        lines.append(f"Статус: {status}")
    if intern.get('CV_Link'):
        lines.append(f"Резюме: {intern.get('CV_Link')}")
    if intern.get('LinkedIn_Link'):
        lines.append(f"LinkedIn: {intern.get('LinkedIn_Link')}")
    return "\n".join(lines)


# --------- resolve chats ---------

def _resolve_candidate_chat(intern: Dict[str, Any], request: Optional[OrchestratorRequest] = None) -> Optional[int]:
    chat_val = intern.get('chat_id') or (getattr(request, 'chat_id', None) if request else None) or intern.get('id')
    try:
        return int(chat_val) if chat_val is not None else None
    except Exception:
        return None


def _find_mentor_chat_by_name(mentor_name: str) -> Optional[int]:
    if not mentor_name:
        return None
    name_norm = mentor_name.strip().lower()
    for helper in ('get_student_by_name', 'find_student_by_name', 'search_student'):
        fn = getattr(sheets_adapter, helper, None)
        if callable(fn):
            try:
                student = fn(mentor_name)
                if student:
                    intern = safe_get_intern(student)
                    chat = intern.get('chat_id') or intern.get('id')
                    try:
                        return int(chat)
                    except Exception:
                        return None
            except Exception:
                pass
    candidates_iter = None
    for attr in ('get_all_students', 'all_students', 'students', 'list_students', 'fetch_all'):
        fn = getattr(sheets_adapter, attr, None)
        if callable(fn):
            try:
                candidates_iter = fn()
                break
            except Exception:
                candidates_iter = None
    if not candidates_iter:
        candidates_iter = getattr(sheets_adapter, 'all_students', None)
    if candidates_iter:
        try:
            for student in candidates_iter:
                intern = safe_get_intern(student)
                name = (intern.get('name') or '').strip().lower()
                if name == name_norm:
                    chat = intern.get('chat_id') or intern.get('id')
                    try:
                        return int(chat)
                    except Exception:
                        return None
        except Exception:
            pass
    return None


def _resolve_head_chat(intern: Dict[str, Any]) -> Optional[int]:
    mentor_id = intern.get('mentor_id')
    if mentor_id:
        try:
            return int(mentor_id)
        except Exception:
            pass
    mentor_field = intern.get('mentor')
    if mentor_field:
        try:
            return int(str(mentor_field))
        except Exception:
            return _find_mentor_chat_by_name(str(mentor_field))
    return None


# --------- core flows ---------

def schedule_interview(request: OrchestratorRequest, head_id: int, interview_start_dt: datetime, duration_minutes: int = 45) -> Dict[str, Any]:
    candidate_id = int(request.user_id)
    student = sheets_adapter.get_student_by_id([candidate_id])
    intern = safe_get_intern(student)
    candidate_name = intern.get('name') or 'Кандидат'

    # create event id (in prod - call calendar adapter)
    event_id = f"meet-{candidate_id}-{int(interview_start_dt.timestamp())}-{uuid.uuid4().hex[:6]}"
    start_iso = interview_start_dt.replace(microsecond=0).isoformat()

    # write to sheet
    try:
        sheets_adapter.update_student_field([
            {'id': candidate_id, 'field': 'interview_event_id', 'new_value': event_id},
            {'id': candidate_id, 'field': 'interview_start_time', 'new_value': start_iso}
        ])
    except Exception as e:
        _log('head_interview_agent', candidate_id, 'sheet_update_failed', f'could not write interview_event_id/start_time: {e}')

    _log('head_interview_agent', candidate_id, 'head_interview_scheduled', f'event_id={event_id}, start={start_iso}')

    # parse and compute notify
    try:
        start_dt_utc = _parse_start_iso_to_utc(start_iso)
    except Exception:
        # fallback
        start_dt_utc = interview_start_dt.astimezone(timezone.utc) if interview_start_dt.tzinfo else interview_start_dt.replace(tzinfo=timezone.utc)

    notify_time = start_dt_utc - timedelta(minutes=30)
    now = _now_utc()

    # debug log
    try:
        _log('head_interview_agent', candidate_id, 'debug_schedule_times',
             f'start_iso={start_iso}, start_dt_utc={start_dt_utc.isoformat()}, notify_time_utc={notify_time.isoformat()}, now_utc={now.isoformat()}')
    except Exception:
        pass

    # schedule or adjust
    schedule_brief = True
    schedule_candidate = True

    if notify_time <= now:
        if start_dt_utc > now:
            notify_time = now + timedelta(seconds=10)
            _log('head_interview_agent', candidate_id, 'notify_time_adjusted', 'notify_time was past; adjusted to now+10s')
        else:
            _log('head_interview_agent', candidate_id, 'start_already_passed', f'start={start_dt_utc.isoformat()}, now={now.isoformat()}')
            schedule_brief = False
            schedule_candidate = False

    # local display in Europe/Paris
    try:
        paris = ZoneInfo("Europe/Paris")
        start_local = start_dt_utc.astimezone(paris)
        start_display = start_local.strftime("%Y-%m-%d %H:%M (%Z)")
    except Exception:
        start_display = start_iso

    head_summary = get_full_candidate_summary_from_sheet(candidate_id)
    brief_text = f"[BRIEF]Через 30 минут начинается собеседование с кандидатом: {candidate_name}"
    if head_summary:
        brief_text += "\n\n" + head_summary
    brief_text += f"\n\nВремя (местное): {start_display}"

    # schedule head brief
    if schedule_brief and head_id:
        ok = _schedule_message_at(candidate_id, head_id, brief_text, notify_time)
        if ok:
            _log('head_interview_agent', candidate_id, 'brief_head_scheduled', f'run_at={notify_time.isoformat()} head_id={head_id}')
        else:
            _log('head_interview_agent', candidate_id, 'brief_head_schedule_failed', 'scheduling attempt returned False')
    else:
        if not head_id:
            _log('head_interview_agent', candidate_id, 'brief_head_skipped', 'no head chat id resolved')

    # schedule candidate reminder
    chat_id = _resolve_candidate_chat(intern, request)
    if schedule_candidate and chat_id:
        candidate_text = f"Напоминание: ваше собеседование с хэдом назначено на {start_display} (примерно через 30 минут)."
        ok = _schedule_message_at(candidate_id, chat_id, candidate_text, notify_time)
        if ok:
            _log('head_interview_agent', candidate_id, 'candidate_reminder_scheduled', f'run_at={notify_time.isoformat()} chat_id={chat_id}')
        else:
            _log('head_interview_agent', candidate_id, 'candidate_reminder_failed', 'scheduling attempt returned False')
    else:
        if not chat_id:
            _log('head_interview_agent', candidate_id, 'candidate_reminder_skipped', 'no chat_id')

    # immediate confirmation to candidate
    if chat_id:
        try:
            send_markdown_safe(chat_id, f"Собеседование с хэдом назначено на {start_display}. Мы отправим хэду краткую сводку за 30 минут и напоминание вам.")
            _log('head_interview_agent', candidate_id, 'candidate_confirmation_sent', f'event_id={event_id}')
        except Exception as e:
            _log('head_interview_agent', candidate_id, 'candidate_confirmation_failed', str(e))

    return {'event_id': event_id, 'start_time': start_iso}


def process_post_interview(candidate_id: int) -> Dict[str, Any]:
    candidate_id = int(candidate_id)
    student = sheets_adapter.get_student_by_id([candidate_id])
    intern = safe_get_intern(student)
    candidate_name = intern.get('name') or 'Кандидат'
    event_id = intern.get('interview_event_id')
    chat_id = _resolve_candidate_chat(intern)

    _log('head_interview_agent', candidate_id, 'post_interview_started', f'event_id={event_id}')

    transcript = ''
    if event_id:
        try:
            # replace with real Meet adapter in prod
            transcript = get_meet_transcript(event_id)
        except Exception as e:
            _log('head_interview_agent', candidate_id, 'transcript_fetch_failed', str(e))
            transcript = ''

    if transcript:
        _log('head_interview_agent', candidate_id, 'transcript_received', f'len={len(transcript)}')
    else:
        _log('head_interview_agent', candidate_id, 'transcript_missing', f'event_id={event_id}')

    # generate AI report via LLM adapter (may raise)
    context = get_full_candidate_summary_from_sheet(candidate_id)
    try:
        ai_report = llm_generate_report(transcript or "", context_summary=context)
    except Exception as e:
        ai_report = ''
        _log('head_interview_agent', candidate_id, 'ai_report_failed', str(e))

    _log('head_interview_agent', candidate_id, 'ai_report_generated', f'len={len(ai_report)}')

    # persist transcript and ai_report
    updates = [
        {'id': candidate_id, 'field': 'transcript', 'new_value': transcript},
        {'id': candidate_id, 'field': 'ai_report', 'new_value': ai_report}
    ]
    try:
        sheets_adapter.update_student_field(updates)
    except Exception as e:
        _log('head_interview_agent', candidate_id, 'sheet_update_failed', f'could not write transcript/ai_report: {e}')

    # ask candidate for feedback
    if chat_id:
        try:
            send_markdown_safe(chat_id, 'Спасибо за интервью. Пожалуйста, оставьте короткий отзыв об опыте интервью. Просто напишите ответным сообщением, без команд.')
            _log('head_interview_agent', candidate_id, 'feedback_student_requested', '')
        except Exception as e:
            _log('head_interview_agent', candidate_id, 'feedback_student_failed', str(e))
    else:
        _log('head_interview_agent', candidate_id, 'feedback_student_skipped', 'no chat_id')

    # request head feedback
    head_chat = None
    if intern.get('mentor_id'):
        try:
            head_chat = int(intern.get('mentor_id'))
        except Exception:
            head_chat = None
    else:
        mentor_field = intern.get('mentor')
        if mentor_field:
            try:
                head_chat = int(mentor_field)
            except Exception:
                head_chat = _find_mentor_chat_by_name(str(mentor_field))

    if head_chat:
        try:
            send_markdown_safe(head_chat, f'AI-отчёт сгенерирован. Пожалуйста, оставьте ваш фидбек по кандидату {candidate_name}. Просто напишите ваш фидбек сообщением, без команд.')
            _log('head_interview_agent', candidate_id, 'feedback_head_requested', f'head_id={head_chat}')
        except Exception as e:
            _log('head_interview_agent', candidate_id, 'feedback_head_failed', str(e))
    else:
        _log('head_interview_agent', candidate_id, 'feedback_head_skipped', 'no head chat id available')

    return {'transcript': transcript, 'ai_report': ai_report}


def submit_head_verdict(candidate_id: int, head_verdict: str, reason: str = '') -> Dict[str, Any]:
    # candidate_id теперь это ID из таблицы (table_id), а не telegram_id
    table_id = int(candidate_id)
    verdict = (head_verdict or '').strip().lower()
    if verdict not in ('approve', 'reject'):
        raise ValueError("verdict must be 'approve' or 'reject'")

    new_stage = 'candidate_final_interview' if verdict == 'approve' else 'candidate_rejected'

    updates = [
        {'id': table_id, 'field': 'stage', 'new_value': new_stage},
        {'id': table_id, 'field': 'head_verdict', 'new_value': verdict},
        {'id': table_id, 'field': 'head_verdict_reason', 'new_value': reason}
    ]
    try:
        sheets_adapter.update_student_field(updates)
    except Exception as e:
        _log('head_interview_agent', table_id, 'sheet_update_failed', f'could not write verdict/stage: {e}')

    _log('head_interview_agent', table_id, f'head_verdict_{verdict}', f'reason={reason}')
    _log('head_interview_agent', table_id, 'head_interview_report_saved', f'final_stage={new_stage}')

    return {'new_stage': new_stage, 'verdict': verdict}


# --------- feedback helpers ---------

def _append_or_replace_field(candidate_id: int, field: str, new_text: str):
    """Append or replace field content. candidate_id should be the table row ID (row[0]), not telegram_id"""
    try:
        # For student feedback, we need to find the table ID by telegram_id
        if field == 'student_feedback':
            student = sheets_adapter.get_student_by_id([candidate_id])
            intern = safe_get_intern(student)
            table_id = intern.get('id')
            if not table_id:
                raise ValueError(f"Could not find table ID for telegram_id {candidate_id}")
        else:
            # For other fields, candidate_id is already the table ID
            table_id = candidate_id
        
        # Get existing content to append
        student = sheets_adapter.get_student_by_id([candidate_id])
        intern = safe_get_intern(student)
        existing = (intern.get(field) or "").strip()
        
        if existing:
            combined = existing + "\n\n" + new_text
        else:
            combined = new_text
        
        sheets_adapter.update_student_field([{'id': int(table_id), 'field': field, 'new_value': combined}])
        _log('head_interview_agent', candidate_id, f'{field}_saved', f'len={len(combined)}')
    except Exception as e:
        _log('head_interview_agent', candidate_id, 'sheet_update_failed', f'could not write {field}: {e}')
        raise


def save_student_feedback(candidate_id: int, feedback_text: str, from_chat: Optional[int] = None):
    if not feedback_text:
        raise ValueError("feedback_text empty")
    # сохраняем фидбек кандидата (candidate_id — telegram id пользователя)
    _append_or_replace_field(int(candidate_id), 'student_feedback', feedback_text)
    _log('head_interview_agent', int(candidate_id), 'feedback_student_received', f'from_chat={from_chat}')

    # Попытка записать стейдж взаимодействия в таблицу (если доступен table row id)
    try:
        student = sheets_adapter.get_student_by_id([int(candidate_id)])
        intern = safe_get_intern(student)
        table_id = intern.get('id') or student.get('id') or student.get('row_id')
        if table_id:
            try:
                sheets_adapter.update_student_field([{
                    'id': int(table_id),
                    'field': 'interaction_stage',
                    'new_value': 'await_head_feedback'
                }])
                _log('head_interview_agent', int(candidate_id), 'interaction_stage_set', 'await_head_feedback')
            except Exception as e:
                _log('head_interview_agent', int(candidate_id), 'set_interaction_stage_failed', str(e))
    except Exception:
        # не критично — продолжаем
        pass

    # После сохранения — уведомляем хэда и сразу присылаем prompt для его фидбека
    try:
        student = sheets_adapter.get_student_by_id([int(candidate_id)])
        intern = safe_get_intern(student)
        mentor = intern.get('mentor_id') or intern.get('mentor')
        head_chat = None
        if mentor:
            try:
                head_chat = int(mentor)
            except Exception:
                head_chat = _find_mentor_chat_by_name(str(mentor))
        if head_chat:
            # 1) уведомление о получении фидбека
            try:
                send_markdown_safe(head_chat, f"📝 **Получен фидбек от кандидата!**Кандидат {intern.get('name', 'Кандидат')} оставил свой фидбек об интервью.")
                _log('head_interview_agent', int(candidate_id), 'notify_head_feedback_received', f'head_chat={head_chat}')
            except Exception as e:
                _log('head_interview_agent', int(candidate_id), 'notify_head_failed', str(e))

            # 2) отдельный prompt: пожалуйста, пришлите ваш фидбек (head_feedback)
            try:
                send_markdown_safe(head_chat, 'Пожалуйста, пришлите ваш фидбек по кандидату сообщением (коротко). После этого отправьте решение: "одобряю" или "отклоняю". После решения отправьте причину решения отдельным сообщением.')
                _log('head_interview_agent', int(candidate_id), 'prompt_head_for_feedback_sent', f'head_chat={head_chat}')
            except Exception as e:
                _log('head_interview_agent', int(candidate_id), 'prompt_head_for_feedback_failed', str(e))
    except Exception:
        _log('head_interview_agent', int(candidate_id), 'notify_head_internal_error', '')

def save_head_feedback(candidate_id: Optional[int], feedback_text: str, head_chat: Optional[int] = None):
    """Save head feedback to the candidate's row using table ID (row[0]), not telegram_id"""
    target_cid = candidate_id
    if target_cid is None and head_chat is not None:
        target_cid = _find_candidate_by_head_chat(head_chat)
    if target_cid is None:
        raise ValueError("candidate_id not provided and could not be resolved by head_chat")
    
    # Use the table ID directly (it's already the row[0] ID)
    try:
        sheets_adapter.update_student_field([{
            'id': int(target_cid), 
            'field': 'head_feedback', 
            'new_value': feedback_text
        }])
        _log('head_interview_agent', int(target_cid), 'feedback_head_received', f'from_head_chat={head_chat}')
    except Exception as e:
        _log('head_interview_agent', int(target_cid), 'sheet_update_failed', f'could not write head_feedback: {e}')
        raise


def _find_candidate_by_head_chat(head_chat: int) -> Optional[int]:
    try:
        for helper in ('get_all_students', 'all_students', 'list_students', 'fetch_all'):
            fn = getattr(sheets_adapter, helper, None)
            if callable(fn):
                for student in fn():
                    intern = safe_get_intern(student)
                    cid = intern.get('id') or student.get('id') or student.get('row_id')
                    try:
                        cid_int = int(cid)
                    except Exception:
                        cid_int = None
                    if intern.get('mentor_id'):
                        try:
                            if int(intern.get('mentor_id')) == int(head_chat):
                                return cid_int
                        except Exception:
                            pass
                    m = intern.get('mentor')
                    try:
                        if m is not None and int(str(m)) == int(head_chat):
                            return cid_int
                    except Exception:
                        pass
    except Exception:
        pass
    return None


def _find_candidate_by_head_id(head_id: int) -> dict:
    """Находит кандидата по ID хэда.

    Логика поиска (по приоритету):
    1. Попробовать определить table_id самого хэда (если в таблице есть запись для telegram id хэда) и сопоставить с mentor_id/mentor у кандидатов.
    2. Сравнить mentor_id или mentor (строка) с переданным head_id.
    3. Попробовать различные вариации приведения типов (str/int).

    Возвращает intern dict (или None).
    """
    try:
        # Получаем возможный table id хэда, если он есть в таблице
        head_table_id = None
        try:
            head_record = sheets_adapter.get_student_by_id([head_id])
            if head_record:
                head_intern = safe_get_intern(head_record)
                head_table_id = head_intern.get('id') or head_record.get('id') or head_record.get('row_id')
        except Exception:
            head_table_id = None

        # Перебираем всех кандидатов и пытаемся найти соответствие
        for helper in ('get_all_students', 'all_students', 'list_students', 'fetch_all'):
            fn = getattr(sheets_adapter, helper, None)
            if callable(fn):
                for student in fn():
                    intern = safe_get_intern(student)
                    mentor_id = intern.get('mentor_id')
                    mentor_field = intern.get('mentor')
                    candidate_table_id = intern.get('id') or student.get('id') or student.get('row_id')
                    # Нормализация и сравнения
                    try:
                        if mentor_id is not None and str(mentor_id) == str(head_id):
                            return {**intern, 'id': candidate_table_id}
                    except Exception:
                        pass
                    try:
                        if mentor_field is not None and str(mentor_field) == str(head_id):
                            return {**intern, 'id': candidate_table_id}
                    except Exception:
                        pass
                    # Сравнение с table id хэда
                    if head_table_id:
                        try:
                            if mentor_id is not None and str(mentor_id) == str(head_table_id):
                                return {**intern, 'id': candidate_table_id}
                            if mentor_field is not None and str(mentor_field) == str(head_table_id):
                                return {**intern, 'id': candidate_table_id}
                        except Exception:
                            pass
        # Если не найдено — пробуем прямой вызов get_student_by_id: возможно, передавали table_id
        try:
            maybe = sheets_adapter.get_student_by_id([head_id])
            if maybe and maybe.get('interns'):
                # если это запись кандидата — вернуть её
                for intern in maybe.get('interns'):
                    return {**intern, 'id': intern.get('id') or maybe.get('id')}
        except Exception:
            pass
    except Exception as e:
        logger.exception(f"Error finding candidate by head_id {head_id}: {e}")
    return None

def _save_head_verdict_reason(table_id: int, reason: str):
    try:
        sheets_adapter.update_student_field([{
            'id': int(table_id),
            'field': 'head_verdict_reason',
            'new_value': reason
        }])
        _log('head_interview_agent', int(table_id), 'head_verdict_reason_saved', f'len={len(reason)}')
    except Exception as e:
        _log('head_interview_agent', int(table_id), 'sheet_update_failed', f'could not write head_verdict_reason: {e}')
        raise


def _process_automatic_flow(candidate_id: int, intern: dict, txt: str, request: OrchestratorRequest) -> str:
    """Автоматический поток обработки без команд"""
    
    # Определяем роль пользователя
    user_role = intern.get('user_role', 'candidate')
    
    # Если пользователь - кандидат
    if user_role == 'candidate':
        return _process_candidate_flow(candidate_id, intern, txt, request)
    
    # Если пользователь - хэд
    elif user_role == 'head':
        return _process_head_flow(candidate_id, intern, txt, request)
    
    # Неизвестная роль
    else:
        return "⚠️ Неизвестная роль пользователя. Обратитесь к администратору."


def _process_candidate_flow(candidate_id: int, intern: dict, txt: str, request: OrchestratorRequest) -> str:
    """Обработка потока для кандидата"""
    
    # Проверяем, есть ли собеседование
    interview_event_id = intern.get('interview_event_id')
    
    # Шаг 1: Если нет собеседования - назначаем автоматически
    if not interview_event_id:
        now = _now_utc()
        default_start = (now + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        head_chat = _resolve_head_chat(intern)
        res = schedule_interview(request, head_id=head_chat or 0, interview_start_dt=default_start)
        candidate_name = intern.get('name') or 'Кандидат'
        return f"✅ Собеседование с {candidate_name} назначено и напоминания созданы (event_id={res.get('event_id')})."
    
    # Шаг 2: Если есть собеседование, но нет AI отчета - запускаем пост-обработку
    ai_report = intern.get('ai_report', '')
    if not ai_report:
        # Автоматически запускаем пост-обработку
        try:
            process_post_interview(candidate_id)
            return "🔄 Автоматически запущена пост-обработка интервью для генерации AI отчета."
        except Exception as e:
            return f"⚠️ Ошибка при запуске пост-обработки: {str(e)}"
    
    # Шаг 3: Если есть AI отчет, но нет фидбека кандидата - просим его
    student_feedback = intern.get('student_feedback', '')
    if not student_feedback:
        # Если пользователь отправил сообщение (не команду) - сохраняем как фидбек
        if txt and not txt.startswith('/'):
            save_student_feedback(candidate_id, txt)
            # Отправляем уведомление хэду для дальнейших шагов (в save_student_feedback мы отправляем prompt)
            return "✅ Спасибо за фидбек! Теперь ожидаем решения хэда."
        else:
            return ("🤖 **Интервью завершено!**\n\n"
                   "Пожалуйста, поделитесь вашим впечатлением об интервью:\n"
                   "• Как прошло собеседование?\n"
                   "• Что понравилось?\n"
                   "• Есть ли предложения по улучшению?\n\n"
                   "Просто напишите ваши мысли ответным сообщением — они автоматически сохранятся как фидбек.")
    
    # Шаг 4: Если есть фидбек кандидата, но нет решения хэда - ждем хэда (или показываем статус)
    head_verdict = intern.get('head_verdict', '')
    if not head_verdict:
        return ("⏳ **Ожидаем решения хэда**\n\n"
               "Ваш фидбек получен. Хэд рассмотрит вашу кандидатуру и примет решение.\n"
               "Мы уведомим вас о результате.")
    
    # Шаг 5: Все завершено - показываем итоговый отчет
    return _show_final_report(intern)


def _process_head_flow(candidate_id: int, intern: dict, txt: str, request: OrchestratorRequest) -> str:
    """Обработка потока для хэда. Пошаговая интерактивная логика:
    1) Ждём фидбек кандидата
    2) Просим и сохраняем head_feedback
    3) Просим и сохраняем verdict (approve/reject)
    4) Просим и сохраняем reason
    Дополнительно: поддержка команды /select_candidate для явного выбора кандидата.
    """
    # candidate_id здесь — telegram id текущего пользователя (хэда)
    head_id = candidate_id

    # Поддержка явного выбора кандидата командой
    if txt and txt.strip().lower().startswith('/select_candidate'):
        parts = txt.split(' ', 1)
        if len(parts) == 1 or not parts[1].strip():
            return "Использование: /select_candidate [ID_строки_таблицы] или /select_candidate [имя кандидата]"
        identifier = parts[1].strip()
        # Если число — считаем это table id
        try:
            maybe_id = int(identifier)
            try:
                student = sheets_adapter.get_student_by_id([maybe_id])
                if student and student.get('interns'):
                    target_intern = safe_get_intern(student)
                    target_intern['id'] = target_intern.get('id') or student.get('id') or student.get('row_id')
                    # Подтвердим выбор и попросим прислать фидбек/решение
                    try:
                        if request and getattr(request, 'chat_id', None):
                            send_markdown_safe(request.chat_id, f"✅ Вы выбрали кандидата: {target_intern.get('name', 'Без имени')} (ID: {target_intern.get('id')}). Пожалуйста, пришлите ваш фидбек сообщением.")
                    except Exception:
                        pass
                    return "✅ Кандидат выбран. Пожалуйста, пришлите ваш фидбек сообщением."
                else:
                    return "Кандидат с таким ID не найден."
            except Exception:
                return "Ошибка при получении данных кандидата по ID."
        except ValueError:
            # Поиск по имени (используем доступные методы адаптера)
            for helper in ('get_student_by_name', 'find_student_by_name', 'search_student'):
                fn = getattr(sheets_adapter, helper, None)
                if callable(fn):
                    try:
                        student = fn(identifier)
                        if student:
                            intern_found = safe_get_intern(student)
                            intern_found['id'] = intern_found.get('id') or student.get('id') or student.get('row_id')
                            try:
                                if request and getattr(request, 'chat_id', None):
                                    send_markdown_safe(request.chat_id, f"✅ Вы выбрали кандидата: {intern_found.get('name', 'Без имени')} (ID: {intern_found.get('id')}). Пожалуйста, пришлите ваш фидбек сообщением.")
                            except Exception:
                                pass
                            return "✅ Кандидат выбран. Пожалуйста, пришлите ваш фидбек сообщением."
                    except Exception:
                        continue
            return "Кандидат по имени не найден. Попробуйте передать numeric ID (например /select_candidate 123)."

    target_candidate = _find_candidate_by_head_id(head_id)
    if not target_candidate:
        return ("⚠️ Кандидат не найден автоматическим поиском."
                "Пожалуйста, выберите кандидата вручную: отправьте команду:"
                "`/select_candidate [ID_строки_таблицы]` или `/select_candidate [имя кандидата]`"
                "После этого пришлите ваш фидбек сообщением.")

    try:
        target_candidate_id = int(target_candidate.get('id'))
    except Exception:
        return "⚠️ Не удалось определить ID кандидата в таблице."

    student_feedback = target_candidate.get('student_feedback', '')
    head_feedback = target_candidate.get('head_feedback', '')
    head_verdict = target_candidate.get('head_verdict', '')
    head_verdict_reason = target_candidate.get('head_verdict_reason', '')

    # Если нет фидбека кандидата - ждем
    if not student_feedback:
        return ("⏳ **Ожидаем фидбек от кандидата**"
               "Кандидат должен сначала оставить свой фидбек об интервью."
               "Мы уведомим вас, когда фидбек будет получен.")

    # Если есть фидбек кандидата, но нет фидбека хэда - принимаем и сохраняем
    if not head_feedback:
        if txt and not txt.startswith('/'):
            # Считаем, что это head_feedback
            try:
                save_head_feedback(target_candidate_id, txt, head_chat=head_id)
                # После сохранения head_feedback — обновим interaction_stage
                try:
                    set_interaction_stage_by_table_id(target_candidate_id, 'await_head_verdict')
                except Exception:
                    pass
                # После сохранения head_feedback — просим принять решение
                try:
                    if request and getattr(request, 'chat_id', None):
                        send_markdown_safe(request.chat_id, '✅ Ваш фидбек сохранён. Пожалуйста, пришлите ваше решение по кандидату: "одобряю" или "отклоняю". Вы также можете сразу указать причину в том же сообщении после слова решения.')
                    _log('head_interview_agent', target_candidate_id, 'prompt_head_for_verdict_sent', f'head_chat={head_id}')
                except Exception as e:
                    _log('head_interview_agent', target_candidate_id, 'prompt_head_for_verdict_failed', str(e))
                return '✅ Ваш фидбек сохранён. Ждём решения.'
            except Exception as e:
                return f'⚠️ Не удалось сохранить фидбек хэда: {e}'
        else:
            return ("👨‍💼 **Время дать фидбек!**"
                   f"Кандидат {target_candidate.get('name', 'Unknown')} оставил свой фидбек."
                   "Пожалуйста, поделитесь вашим мнением (одно сообщение) — оно автоматически сохранится как фидбек хэда.")

    # Если есть фидбек хэда, но нет решения - принимаем решение
    if head_feedback and not head_verdict:
        if txt and not txt.startswith('/'):
            txt_lower = txt.lower()
            approve_kw = ['одобряю', 'approve', 'принимаю', 'найм', 'hire', 'да', 'yes']
            reject_kw = ['отклоняю', 'reject', 'не подходит', 'no hire', 'нет', 'no']
            verdict = None
            reason = ''
            # Попытаемся найти ключевое слово и выделить причину
            for kw in approve_kw:
                if kw in txt_lower:
                    verdict = 'approve'
                    # anything after the keyword -> reason
                    idx = txt_lower.find(kw)
                    reason = txt[idx + len(kw):].strip()
                    break
            if not verdict:
                for kw in reject_kw:
                    if kw in txt_lower:
                        verdict = 'reject'
                        idx = txt_lower.find(kw)
                        reason = txt[idx + len(kw):].strip()
                        break
            if not verdict:
                return ("🤔 Не понял ваше решение. Пожалуйста, напишите:"
                       "• 'одобряю' или 'принимаю' для положительного решения"
                       "• 'отклоняю' или 'не подходит' для отрицательного решения"
                       "Вы можете добавить причину в том же сообщении после слова решения.")

            # Сохраняем вердикт (и причину, если есть)
            try:
                submit_head_verdict(target_candidate_id, verdict, reason)
                # Обновим interaction_stage
                try:
                    set_interaction_stage_by_table_id(target_candidate_id, 'await_head_reason' if not reason else 'completed')
                except Exception:
                    pass
            except Exception as e:
                return f"⚠️ Ошибка при сохранении решения: {e}"

            # Если причины не было в сообщении — попросим её отдельно
            if not reason:
                try:
                    if request and getattr(request, 'chat_id', None):
                        send_markdown_safe(request.chat_id, 'Пожалуйста, пришлите причину вашего решения отдельным сообщением.')
                        _log('head_interview_agent', target_candidate_id, 'prompt_head_for_reason_sent', f'head_chat={head_id}')
                except Exception:
                    pass
                return f"✅ Принято решение: {verdict}. Ждём причину."
            else:
                # Всё готово — запускаем пост-обработку (если нужно)
                try:
                    process_post_interview(target_candidate_id)
                    set_interaction_stage_by_table_id(target_candidate_id, 'completed')
                except Exception:
                    pass
                return f"✅ Принято решение: {verdict}. Причина сохранена."
        else:
            return ("🎯 **Примите финальное решение!**"
                   f"Кандидат {target_candidate.get('name', 'Unknown')} готов к финальному решению."
                   "Напишите ваше решение: 'одобряю' + причина (опционально) или 'отклоняю' + причина.")

    # Если вердикт есть, но нет причины — сохраняем причину
    if head_verdict and not head_verdict_reason:
        if txt and not txt.startswith('/'):
            try:
                _save_head_verdict_reason(target_candidate_id, txt)
                # После сохранения причины — запустим пост-обработку
                try:
                    process_post_interview(target_candidate_id)
                    set_interaction_stage_by_table_id(target_candidate_id, 'completed')
                except Exception:
                    pass
                return "✅ Причина сохранена. Спасибо — процесс завершён."
            except Exception as e:
                return f"⚠️ Не удалось сохранить причину: {e}"
        else:
            return "Пожалуйста, пришлите причину вашего решения отдельным сообщением."

    # Всё завершено — показываем итоговый отчёт
    return _show_final_report(target_candidate)



def _notify_head_for_feedback(candidate_id: int, intern: dict) -> None:
    """Отправляет уведомление хэду о получении фидбека от кандидата (legacy, используется в некоторых местах).
    Для новых сценариев используем save_student_feedback, который теперь сразу отправляет prompt.
    """
    try:
        mentor_id = intern.get('mentor_id')
        if mentor_id:
            candidate_name = intern.get('name', 'Кандидат')
            message = (f"📝 **Получен фидбек от кандидата!**\n\n"
                      f"Кандидат {candidate_name} оставил свой фидбек об интервью.\n\n"
                      f"Пожалуйста, поделитесь вашим мнением и примите решение.")
            send_markdown_safe(mentor_id, message)
    except Exception as e:
        print(f"Error notifying head: {e}")


def _is_user_head(candidate_id: int, intern: dict) -> bool:
    """Проверяет, является ли пользователь хэдом"""
    # Ищем кандидатов, для которых текущий пользователь является хэдом
    try:
        for helper in ('get_all_students', 'all_students', 'list_students', 'fetch_all'):
            fn = getattr(sheets_adapter, helper, None)
            if callable(fn):
                for student_data in fn():
                    student_intern = safe_get_intern(student_data)
                    if student_intern.get('mentor_id') == candidate_id:
                        return True
    except Exception:
        pass
    return False


def _show_final_report(intern: dict) -> str:
    """Показывает итоговый отчет"""
    report_parts = []
    
    # AI отчет
    ai_report = intern.get('ai_report', '')
    if ai_report:
        report_parts.append(f"🤖 **AI Отчет:**\n{ai_report}")
    
    # Фидбек кандидата
    student_feedback = intern.get('student_feedback', '')
    if student_feedback:
        report_parts.append(f"👤 **Фидбек кандидата:**\n{student_feedback}")
    
    # Фидбек хэда
    head_feedback = intern.get('head_feedback', '')
    if head_feedback:
        report_parts.append(f"👨‍💼 **Фидбек хэда:**\n{head_feedback}")
    
    # Вердикт
    verdict = intern.get('head_verdict', '')
    verdict_reason = intern.get('head_verdict_reason', '')
    if verdict:
        verdict_emoji = "✅" if verdict.lower() == 'approve' else "❌"
        report_parts.append(f"{verdict_emoji} **Финальное решение:** {verdict}")
        if verdict_reason:
            report_parts.append(f"📝 **Причина:** {verdict_reason}")
    
    if not report_parts:
        return "🤖 Процесс завершен, но отчеты не найдены."
    
    return "🎉 **Процесс завершен!**\n\n" + "\n\n".join(report_parts)


def response(request: OrchestratorRequest) -> str:
    candidate_id = int(request.user_id)
    student = sheets_adapter.get_student_by_id([candidate_id])
    intern = safe_get_intern(student)
    txt = (request.text or '').strip()

    # Обрабатываем специальные команды (отладка)
    if txt.lower().startswith('/debug'):
        if txt.lower() == '/debug_roles':
            # Отладочная информация о ролях
            debug_parts = []
            debug_parts.append(f"🆔 **Ваш ID:** {candidate_id}")
            debug_parts.append(f"📝 **Имя:** {intern.get('name', 'Не указано')}")
            debug_parts.append(f"👨‍💼 **Mentor ID:** {intern.get('mentor_id', 'Не указано')}")
            debug_parts.append(f"💬 **Chat ID:** {intern.get('chat_id', 'Не указано')}")
            
            # Ищем кандидатов, для которых текущий пользователь является хэдом
            candidates_as_head = []
            try:
                for helper in ('get_all_students', 'all_students', 'list_students', 'fetch_all'):
                    fn = getattr(sheets_adapter, helper, None)
                    if callable(fn):
                        for student_data in fn():
                            student_intern = safe_get_intern(student_data)
                            if student_intern.get('mentor_id') == candidate_id:
                                candidate_id_found = student_data.get('id') or student_data.get('row_id')
                                candidate_name = student_intern.get('name', 'Без имени')
                                candidates_as_head.append(f"{candidate_name} (ID: {candidate_id_found})")
            except Exception:
                pass
            
            if candidates_as_head:
                debug_parts.append(f"👨‍💼 **Вы хэд для кандидатов:** {', '.join(candidates_as_head)}")
            else:
                debug_parts.append("👨‍💼 **Вы не являетесь хэдом ни для кого**")
            
            return "\n".join(debug_parts)
        
        elif txt.lower() == '/debug_info':
            # Показать отладочную информацию
            debug_parts = []
            debug_parts.append(f"🆔 **Ваш ID:** {candidate_id}")
            debug_parts.append(f"📝 **Имя:** {intern.get('name', 'Не указано')}")
            debug_parts.append(f"👨‍💼 **Mentor ID:** {intern.get('mentor_id', 'Не указано')}")
            debug_parts.append(f"💬 **Chat ID:** {intern.get('chat_id', 'Не указано')}")
            
            # Проверяем разрешение хэда
            head_chat = _resolve_head_chat(intern)
            if head_chat:
                debug_parts.append(f"✅ **Хэд найден:** {head_chat}")
            else:
                debug_parts.append("❌ **Хэд не найден** - сообщения хэду не отправляются")
            
            # Проверяем chat_id кандидата
            candidate_chat = _resolve_candidate_chat(intern, request)
            if candidate_chat:
                debug_parts.append(f"✅ **Chat ID кандидата:** {candidate_chat}")
            else:
                debug_parts.append("❌ **Chat ID кандидата не найден**")
            
            return "\n".join(debug_parts)
        
        elif txt.lower().startswith('/set_mentor'):
            # Команда для установки mentor_id
            parts = txt.split(' ', 1)
            if len(parts) == 2:
                try:
                    mentor_id = int(parts[1])
                    sheets_adapter.update_student_field([{
                        'id': candidate_id, 
                        'field': 'mentor_id', 
                        'new_value': mentor_id
                    }])
                    return f"✅ Mentor ID установлен: {mentor_id}"
                except ValueError:
                    return "❌ Ошибка: mentor_id должен быть числом"
            else:
                return "Использование: /set_mentor [ID_хэда]"
    
    # Основная автоматическая логика
    return _process_automatic_flow(candidate_id, intern, txt, request)



# --------- lightweight Meet transcript stub (override in prod) ---------
def get_meet_transcript(event_id: str) -> str:
    if not event_id:
        return ''
    if 'notrans' in str(event_id):
        return ''
    return f"Демо-транскрипт для события {event_id}"

# ----------------- Дополнительные вспомогательные функции -----------------

def set_interaction_stage_by_table_id(table_id: int, stage: str) -> None:
    """Установить поле interaction_stage для строки таблицы (table row id)."""
    try:
        sheets_adapter.update_student_field([{
            'id': int(table_id),
            'field': 'interaction_stage',
            'new_value': stage
        }])
        _log('head_interview_agent', int(table_id), 'interaction_stage_set_by_table', stage)
    except Exception as e:
        _log('head_interview_agent', int(table_id), 'set_interaction_stage_failed', str(e))
        raise


def get_interaction_stage_for_candidate(candidate_telegram_id: int) -> Optional[str]:
    """Получить interaction_stage по telegram_id кандидата (если указано в таблице)."""
    try:
        student = sheets_adapter.get_student_by_id([int(candidate_telegram_id)])
        intern = safe_get_intern(student)
        return intern.get('interaction_stage')
    except Exception:
        return None

# Конец файла
