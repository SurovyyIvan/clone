# adapters/llm_adapter.py
# LLM adapter — совместимость с openai старой и новой версий
# Возвращает строковый AI-отчёт по транскрипту, использует retry/backoff
# Все сообщения/логи — на русском (но технические строки оставлены англ. для ясности)

import time
import logging
from typing import List, Optional, Any

from settings import settings  # предполагается, что у вас есть модуль settings с нужными полями

logger = logging.getLogger(__name__)

OPENAI_API_KEY = getattr(settings, "OPENAI_API_KEY", None)
OPENAI_MODEL = getattr(settings, "OPENAI_DEFAULT_MODEL", None) or "gpt-4o-mini"
OPENAI_MAX_RETRIES = int(getattr(settings, "OPENAI_MAX_RETRIES", 3))

# Пытаемся импортировать пакет openai — может быть либо старый интерфейс, либо новый
try:
    import openai  # type: ignore
except Exception:
    openai = None  # type: ignore

def _create_openai_client() -> Optional[Any]:
    """
    Возвращает объект-клиент, совместимый с установленной версией openai.
    - Для openai>=1.0.0: возвращается экземпляр openai.OpenAI(api_key=...)
    - Для старых версий: возвращается модуль openai (он предоставляет ChatCompletion)
    """
    if openai is None:
        return None

    # новая модель клиента (openai>=1.0.0)
    if hasattr(openai, "OpenAI"):
        try:
            # Если ключ передан — установим при инициализации клиента
            client = openai.OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else openai.OpenAI()
            return client
        except Exception as e:
            logger.warning("Не удалось создать openai.OpenAI клиент: %s", e)
            # fall through -> попробуем вернуть модуль для совместимости
            return openai

    # старый пакет — просто возвращаем модуль
    return openai

def _chunk_text_by_size(text: str, chunk_size: int = 10000) -> List[str]:
    if not text:
        return []
    chunks = []
    i = 0
    L = len(text)
    while i < L:
        chunks.append(text[i:i + chunk_size])
        i += chunk_size
    return chunks

def _extract_content_from_response(resp: Any) -> str:
    """
    Попытаться извлечь текст из разных форм ответа OpenAI:
    - dict-like (старые ответы)
    - объект с .choices (новый клиент)
    """
    try:
        # dict-like (например старый openai возвращал dict)
        if isinstance(resp, dict):
            choices = resp.get("choices") or []
            if choices:
                first = choices[0]
                # new-ish structure: message: {role, content}
                msg = first.get("message") or {}
                if isinstance(msg, dict):
                    return msg.get("content", "") or ""
                # fallback to text
                return first.get("text", "") or ""

        # object-like (новый OpenAI client возвращает объект с .choices)
        if hasattr(resp, "choices") and resp.choices:
            c = resp.choices[0]
            # try message.content
            try:
                if hasattr(c, "message"):
                    # c.message may be an object or dict-like
                    message = c.message
                    # attribute access
                    content = getattr(message, "content", None)
                    if content:
                        return content
                    # dict-like access
                    try:
                        return message.get("content", "") or ""
                    except Exception:
                        pass
            except Exception:
                pass
            # fallback to text attribute
            return getattr(c, "text", "") or ""
    except Exception:
        logger.debug("Не удалось распарсить ответ OpenAI", exc_info=True)
    return ""

def _call_openai_chat(messages: List[dict], max_tokens: int = 1024, temperature: float = 0.2) -> str:
    """
    Универсальный вызов чата, поддерживающий старый и новый API openai.
    Возвращает текст ответа ассистента.
    При ошибках пытается повторить (retries).
    """
    client = _create_openai_client()
    if client is None:
        raise RuntimeError("OpenAI не настроен или пакет openai не установлен")

    last_exc = None
    for attempt in range(1, OPENAI_MAX_RETRIES + 1):
        try:
            # Новый стиль: client.chat.completions.create(...)
            if hasattr(client, "chat") and hasattr(client.chat, "completions"):
                resp = client.chat.completions.create(
                    model=OPENAI_MODEL,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                content = _extract_content_from_response(resp)
                return content or ""

            # Старый стиль: openai.ChatCompletion.create(...)
            # client может быть модулем openai или экземпляром; пробуем оба варианта
            if hasattr(client, "ChatCompletion"):
                resp = client.ChatCompletion.create(
                    model=OPENAI_MODEL,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                content = _extract_content_from_response(resp)
                return content or ""

            # Если client — модуль openai и выше не сработало — попробовать напрямую
            if openai is not None and hasattr(openai, "ChatCompletion"):
                resp = openai.ChatCompletion.create(
                    model=OPENAI_MODEL,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                content = _extract_content_from_response(resp)
                return content or ""

            raise RuntimeError("Не найден поддерживаемый метод API OpenAI в установленном пакете")
        except Exception as e:
            last_exc = e
            short = str(e)
            logger.warning("OpenAI call failed (attempt %s/%s): %s", attempt, OPENAI_MAX_RETRIES, short)
            # Если это конкретная ошибка о том что ChatCompletion удалён — даём понятное сообщение при финальной ошибке
            if attempt < OPENAI_MAX_RETRIES:
                time.sleep(2 ** attempt)
            else:
                guidance = (
                    "OpenAI API вызов завершился неудачей.\n"
                    "Если вы обновили пакет openai до версии >=1.0.0, убедитесь, что адаптер использует\n"
                    "новый интерфейс (openai.OpenAI() и client.chat.completions.create(...)).\n"
                    "Альтернативно: зафиксируйте старую версию пакета, например: pip install openai==0.28\n"
                )
                logger.debug("Final OpenAI exception: %s", repr(last_exc))
                raise RuntimeError(guidance + "\nOriginal error: " + short) from e

def generate_report_from_transcript(transcript: str, context_summary: Optional[str] = None) -> str:
    """
    Основная функция: разбивает длинный транскрипт на чанки, суммирует их и агрегирует в финальный HR-отчёт.
    Возвращает строку (пустую строку возможна, но обычно — текст).
    Если OpenAI не настроен — возвращает безопасный fallback.
    """
    if not transcript:
        return "AI-отчёт: транскрипт отсутствует; можно сгенерировать отчёт по заметкам и фидбекам."

    # Если openai не установлен или ключ не задан — fallback
    if openai is None or not OPENAI_API_KEY:
        snippet = transcript[:1500].strip()
        return f"AI-отчёт (fallback): транскрипт присутствует, длина ~{len(transcript)} знаков.\nПример:\n{snippet}..."

    chunks = _chunk_text_by_size(transcript, chunk_size=10000)
    per_chunk_summaries: List[str] = []

    system_prompt_chunk = (
        "Ты — ассистент HR. На входе часть стенограммы интервью. Сформируй краткое резюме (3-6 предложений): "
        "ключевые сильные стороны, риски/пробелы, краткая рекомендация. Работай строго по тексту."
    )

    for idx, chunk in enumerate(chunks):
        user_msg = f"Часть {idx + 1}/{len(chunks)} стенограммы:\n\n{chunk}\n\nСформируй краткое резюме и буллеты."
        messages = [
            {"role": "system", "content": system_prompt_chunk},
            {"role": "user", "content": user_msg}
        ]
        try:
            summary = _call_openai_chat(messages, max_tokens=600, temperature=0.2) or ""
        except Exception as e:
            # не выбрасываем дальше — собираем partial summaries
            logger.warning("OpenAI chunk summarization failed: %s", e)
            summary = ""
        per_chunk_summaries.append(summary.strip())

    # Составляем агрегирующий запрос
    agg_system = (
        "Ты — ассистент, агрегирующий краткие резюме частей интервью в единый HR-отчёт. "
        "Сформируй: краткое summary (3-5 предложений), сильные стороны (3-6), риски (3-6), рекомендация (approve/reject/needs_followup) с кратким обоснованием."
    )
    agg_user = ""
    if context_summary:
        agg_user += f"Контекст по кандидату:\n{context_summary}\n\n---\n\n"
    agg_user += "Краткие резюме по частям интервью:\n\n" + "\n\n---\n\n".join(per_chunk_summaries)

    try:
        agg_messages = [
            {"role": "system", "content": agg_system},
            {"role": "user", "content": agg_user}
        ]
        final_report = _call_openai_chat(agg_messages, max_tokens=1200, temperature=0.2) or ""
    except Exception as e:
        logger.warning("OpenAI aggregation failed: %s", e)
        final_report = ""

    if not final_report:
        # собрать partial response из первых summary, чтобы не возвращать пустоту
        head = per_chunk_summaries[0] if per_chunk_summaries else transcript[:1000]
        tail = per_chunk_summaries[1] if len(per_chunk_summaries) > 1 else ""
        return f"AI-отчёт (partial):\n\n{head}\n\n{tail}"

    return final_report.strip()
