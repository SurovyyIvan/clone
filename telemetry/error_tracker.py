from opentelemetry.trace import Status, StatusCode
from opentelemetry import trace
import functools
import logging
import inspect
import time

logger = logging.getLogger(__name__)

def track_error(span_name=None):
    """
    Декоратор для трейсинга ошибок с созданием span
    """
    def decorator(func):
        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            name = span_name or func.__name__
            tracer = trace.get_tracer("app.operations")
            
            # Создаем новый span
            with tracer.start_as_current_span(name) as span:
                try:
                    result = func(*args, **kwargs)
                    span.set_status(Status(StatusCode.OK))
                    return result
                except Exception as e:
                    span.record_exception(e)
                    span.set_status(Status(StatusCode.ERROR, str(e)))
                    span.set_attribute("error.type", type(e).__name__)
                    # Пробрасываем исключение дальше
                    raise
        
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            name = span_name or func.__name__
            tracer = trace.get_tracer("app.operations")
            
            # Создаем новый span
            with tracer.start_as_current_span(name) as span:
                try:
                    result = await func(*args, **kwargs)
                    span.set_status(Status(StatusCode.OK))
                    return result
                except Exception as e:
                    span.record_exception(e)
                    span.set_status(Status(StatusCode.ERROR, str(e)))
                    span.set_attribute("error.type", type(e).__name__)
                    # Пробрасываем исключение дальше
                    raise
        
        if inspect.iscoroutinefunction(func):
            return async_wrapper
        else:
            return sync_wrapper
    
    return decorator

def with_retry(max_retries=3, initial_delay=1, until_success=False):
    """
    Декоратор для повторного выполнения функции при ошибках.
    
    :param max_retries: Максимальное количество попыток.
    :param initial_delay: Начальная задержка между попытками.
    :param until_success: Если True, функция повторяется до успешного выполнения.
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            delay = initial_delay
            attempt = 0
            while True:
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    logger = logging.getLogger(__name__)
                    logger.error(f"Error in {func.__name__}: {e}")

                    if "Quota exceeded" in str(e) or "429" in str(e):
                        logger.warning(f"Quota exceeded, backing off {delay}s...")
                        time.sleep(delay)
                        delay = min(delay * 2, 60)  # максимум 60 секунд
                        attempt += 1
                        if not until_success and attempt >= max_retries:
                            logger.error("Max retries exceeded. Raising exception.")
                            raise
                        continue

                    if "Last update timestamp conflict" in str(e):
                        logger.info("Conflict detected, retrying...")
                        time.sleep(delay)
                        delay = min(delay * 2, 60)
                        attempt += 1
                        if not until_success and attempt >= max_retries:
                            logger.error("Max retries exceeded. Raising exception.")
                            raise
                        continue

                    # Для других ошибок
                    attempt += 1
                    if not until_success and attempt >= max_retries:
                        logger.error("Max retries exceeded. Raising exception.")
                        raise
                    time.sleep(delay)
                    delay = min(delay * 2, 60)
        return wrapper
    return decorator