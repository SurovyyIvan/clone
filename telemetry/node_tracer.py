from opentelemetry import trace
from functools import wraps
import inspect
import logging

def trace_node(node_name=None, agent_type=None, decision_point=None):
    """
    Декоратор для обертки узлов LangGraph в spans с дополнительными атрибутами
    
    Args:
        node_name: Имя узла (например, "route_message")
        agent_type: Тип агента (например, "classification_agent") 
        decision_point: Точка принятия решения (например, "message_routing")
    """
    def decorator(func):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            name = node_name or func.__name__
            
            tracer = trace.get_tracer("langgraph.nodes")
            with tracer.start_as_current_span(name) as span:
                # Устанавливаем базовые атрибуты
                span.set_attribute("node.name", name)
                span.set_attribute("node.type", "langgraph")
                
                # кастомные атрибуты
                if agent_type:
                    span.set_attribute("agent.type", agent_type)
                if decision_point:
                    span.set_attribute("decision.point", decision_point)
                
                # Добавляем информацию о аргументах
                try:
                    span.set_attribute("node.input_args", str(args))
                    span.set_attribute("node.input_kwargs", str(kwargs))
                except:
                    pass  # Не ломаемся если не можем сериализовать
                
                logger = logging.getLogger("langgraph")
                logger.info(f"Starting node: {name}")
                
                try:
                    result = await func(*args, **kwargs)
                    
                    try:
                        span.set_attribute("node.output", str(result))
                    except:
                        pass
                    
                    span.set_status(trace.Status(trace.StatusCode.OK))
                    logger.info(f"Completed node: {name}")
                    return result
                    
                except Exception as e:
                    span.record_exception(e)
                    span.set_status(trace.Status(trace.StatusCode.ERROR, str(e)))
                    
                    # Добавляем больше контекста
                    span.set_attribute("error.type", type(e).__name__)
                    span.set_attribute("error.message", str(e))
                    
                    # Безопасное логирование
                    try:
                        logger.error(f"Node {name} failed: {type(e).__name__}: {str(e)}")
                    except Exception:
                        pass  # Избегаем рекурсии
        
        @wraps(func)
        def sync_wrapper(*args, **kwargs): # для синхронной функции
            name = node_name or func.__name__
            
            tracer = trace.get_tracer("langgraph.nodes")
            with tracer.start_as_current_span(name) as span:
                span.set_attribute("node.name", name)
                span.set_attribute("node.type", "langgraph")
                
                if agent_type:
                    span.set_attribute("agent.type", agent_type)
                if decision_point:
                    span.set_attribute("decision.point", decision_point)
                
                logger = logging.getLogger("langgraph")
                logger.info(f"Starting node: {name}")
                
                try:
                    result = func(*args, **kwargs)
                    span.set_status(trace.Status(trace.StatusCode.OK))
                    logger.info(f"Completed node: {name}")
                    return result
                    
                except Exception as e:
                    span.record_exception(e)
                    span.set_status(trace.Status(trace.StatusCode.ERROR, str(e)))
                    
                    # Добавляем больше контекста
                    span.set_attribute("error.type", type(e).__name__)
                    span.set_attribute("error.message", str(e))
                    
                    # Безопасное логирование
                    try:
                        logger.error(f"Node {name} failed: {type(e).__name__}: {str(e)}")
                    except Exception:
                        pass  # Избегаем рекурсии
        
        return async_wrapper if inspect.iscoroutinefunction(func) else sync_wrapper
    
    return decorator