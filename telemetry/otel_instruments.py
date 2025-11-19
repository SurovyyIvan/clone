from dotenv import load_dotenv
import os
import logging
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

load_dotenv()

def setup_basic_logging():
    """Базовая настройка логирования для видимости логов"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(levelname)s - %(message)s',
        handlers=[logging.StreamHandler()]
    )

def setup_opentelemetry() -> None:
    """
    Инициализация OpenTelemetry
    """
    # Создаем ресурс с именем нашего сервиса
    resource = Resource.create({
        "service.name": os.getenv("OTEL_SERVICE_NAME"),
        "environment": os.getenv("OTEL_RESOURCE_ATTRIBUTES")
    })
    
    setup_basic_logging()

    WORK_WITH_TELEMETY = os.getenv("WORK_WITH_TELEMETRY")
    if WORK_WITH_TELEMETY == 'False' or WORK_WITH_TELEMETY == 'false' or WORK_WITH_TELEMETY is None:
        logging.warning("Внимание, отключена трассировка")
        return

    # Настраиваем провайдер трассировок
    tracer_provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(tracer_provider)


    otlp_endpoint = os.getenv("OTLP_ENDPOINT")
    if otlp_endpoint:
        # Настройка экспортера
        jaeger_exporter = OTLPSpanExporter(
            endpoint=otlp_endpoint
        )
        tracer_provider.add_span_processor(
            BatchSpanProcessor(jaeger_exporter)
        )

        # Включаем автоматическую инструментацию
        RequestsInstrumentor().instrument()

        logging.info(f"Jaeger настроен на {os.getenv("OTLP_ENDPOINT")}")
        logging.info(f"UI доступен по {os.getenv("UI_ENDPOINT")}")
    else:
        logging.warning("ВНИМАНИЕ, ПЕРЕМЕННЫЕ ОКРУЖЕНИЯ JAEGER не настроены корректно")