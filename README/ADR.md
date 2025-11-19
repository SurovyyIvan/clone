# Контракт между Агентом и Оркестратором

## Входные данные агента

Агент получает `OrchestratorRequest`:

```python
class OrchestratorRequest(BaseModel):
    user_id: int
    chat_id: int
    role: str
    text: str
```

## Выходные данные агента

Агент возвращает строку - сообщение для отправки пользователю:

```python
def response(request: OrchestratorRequest) -> str:
    # обработка агентом
    return "сообщение для пользователя"
```

## Работа оркестратора

Оркестратор:

1. Получает запрос от Telegram бота
2. Определяет подходящий пайплайн/агента
3. Вызывает функцию агента
4. Отправляет возвращенное сообщение пользователю
5. В случае ненахождения нужного пайплайна - логирует ошибку и сообщает пользователю о невозможности обработки сообщения.

# Структуры состояний агентов

## IntroAgentState

```python
class IntroAgentState(TypedDict):
    candidate_id: str
    chat_id: int
    current_user_message: str
    cv_link: Optional[str]
    linkedin_link: Optional[str]
    is_ready_for_task: Optional[bool]
    last_message: Optional[str]
    message_history: List[Dict[str, str]]
```

# Действия в логах (Master Log)

## Orchestrator Actions:

- ```pipeline_error``` - ошибка определения pipeline

## Intro Agent Actions

- ```intro_started``` - начало intro этапа
- ```cv_received``` - получено CV (с указанием метода)
- ```li_received ```- получен LinkedIn
- ```asked_ready``` - запрос о готовности к заданию
- ```ready_for_task_yes``` - подтверждение готовности
- ```ready_for_task_no``` - отказ от задания
- ```clarify_ready``` - уточнение готовности
- ```intro_completed``` - завершение intro этапа
- ```handover_triggered``` - передача техинтервьюеру

# Примеры входов/выходов

## Intro Agent

### Вход:

```python
OrchestratorRequest(
    user_id=12345,
    chat_id=67890,
    role="candidate_intro",
    text="Вот мое резюме: https://example.com/cv.pdf"
)
```

### Выход:

```
"Отлично! Я получил ваше резюме. Теперь, если у вас есть профиль LinkedIn, пришлите ссылку (необязательно)."
```

### Лог:

```json
{
  "ts": "2023-11-15T10:30:00Z",
  "actor": "agent:intro",
  "user_telegram_id": 12345,
  "action": "cv_received",
  "details": "CV received (method: link, value: https://example.com/cv.pdf)"
}
```