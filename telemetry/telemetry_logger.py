import os
import logging
import json
from opentelemetry import trace
from datetime import datetime
from adapters.sheetsAdapter import SheetsAdapter
import asyncio
from concurrent.futures import ThreadPoolExecutor

class CustomJsonFormatter(logging.Formatter):
    """
    Кастомный форматтер, выводящий логи в формате JSON и в MasterSheetLogs
    """
    def __init__(self, fmt=None, datefmt=None, addToMasterLog = True):
        super().__init__(fmt=fmt, datefmt=datefmt)
        self.addToMasterLog = addToMasterLog
        self.executor = ThreadPoolExecutor(max_workers=2)
        if(addToMasterLog):
            try:
                self.adapter = SheetsAdapter()
            except Exception as e:
                logging.error(f"Ошибка при инициализации Adapter в CustomJsonFormatter: {e}")

    async def async_log_to_master(self, log_data):
        """Асинхронная запись в отдельном потоке"""
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(
                self.executor, 
                self.safe_log_to_master, 
                log_data
            )
        except Exception:
            pass  # Молча игнорируем ошибки логирования (для избежания рекурсии логирования)

    def format(self, record):
        message = record.getMessage()
        
        current_span = trace.get_current_span()

        trace_id = None
        span_id = None

        # Кастомные параметры трекина спанов    
        node_name = None

        span_context = current_span.get_span_context()

        if span_context and span_context.is_valid and span_context.trace_flags.sampled:
            span_context = current_span.get_span_context()
            # Проверяем, что контекст валиден (is_valid) и отслеживается (is_recording)
            if span_context and span_context.is_valid and span_context.trace_flags.sampled:
                trace_id = format(span_context.trace_id, '032x')
                span_id = format(span_context.span_id, '016x')
                    # Получаем имя узла из атрибутов спана
            node_name = current_span.attributes.get("node.name") if hasattr(current_span, 'attributes') else None

        #Создаем словарь для JSON-объекта
        log_data = {
            'timestamp': datetime.fromtimestamp(record.created).isoformat(),
            'level': record.levelname,
            'logger': record.name,
            'message': message,
            'trace_id': trace_id,
            'span_id': span_id
        }
        
        if node_name:
            log_data['node_name'] = node_name

        if record.exc_info:
            log_data['exception'] = self.formatException(record.exc_info)

        if self.addToMasterLog:
            asyncio.create_task(self.log_to_master_log(log_data))
        
        # Возвращаем все в виде JSON-строки
        return json.dumps(log_data, ensure_ascii=False)

class NoTracebackFilter(logging.Filter):
    def filter(self, record):
        # Убираем traceback из сообщений
        if hasattr(record, 'exc_info') and record.exc_info:
            record.exc_info = None
            record.exc_text = None
        return True

def setup_logger():
    """
    Запуск логирования телеметрия в JSON формате
    """
    logger = logging.getLogger()
    
    WORK_WITH_JSON_LOGS = os.getenv("WORK_WITH_TELEMETRY")
    if WORK_WITH_JSON_LOGS == 'False' or WORK_WITH_JSON_LOGS == 'false' or WORK_WITH_JSON_LOGS is None:
        logging.warning("Внимание, отключено JSON логирование")
        return
    
    # Проверяем, нет ли уже нашего обработчика
    has_custom_handler = any(
        isinstance(handler, logging.StreamHandler) and 
        isinstance(handler.formatter, CustomJsonFormatter) 
        for handler in logger.handlers
    )
    
    if not has_custom_handler:
        handler = logging.StreamHandler()
        formatter = CustomJsonFormatter(addToMasterLog=False) # Не логируем ВСЕ сообщения в master log для быстрого инференса
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    
    logger.setLevel(logging.INFO)
    logger.addFilter(NoTracebackFilter()) # Убираем traceback из сообщений

    # Аналогично для langgraph логгера
    langgraph_logger = logging.getLogger("langgraph")
    if not langgraph_logger.handlers:
        langgraph_handler = logging.StreamHandler()
        langgraph_handler.setFormatter(CustomJsonFormatter(addToMasterLog=False))
        langgraph_logger.addHandler(langgraph_handler)
    langgraph_logger.setLevel(logging.INFO)
    
    logger.propagate = True