# AI_Assistant_Bot

## Настройка окружения

1. Скопируйте .env.example в .env и установите зависимости

```bash
copy .env.example .env

pip install -r requirements.txt
```

Отредактируйте созданный .env файл вашими ключами

2. Загрузите переменные окружения в ваш скрипт

```python
from dotenv import load_dotenv

load_dotenv()
SERVICE_ACCOUNT_KEY = os.getenv('SERVICE_ACCOUNT_KEY') # загрузка переменной из окружения
```

## Где получить API (как дать доступ к Google Sheets)

1. Создайте Google Cloud Service Account
2. Перейдите в `IAM & Admin`
3. `Service accounts` -> `Create service account`
4. После процедуры создания сервисного аккаунта перейдите в `Service accounts` -> `Actions` -> `Manage Keys` и скачайте JSON файл
5. Включить API (один раз на проект)
APIs & Services → Enable APIs: включить Google Sheets API.
(Опционально для будущего создания файлов) включить Google Drive API.
6. Откройте JSON и скопируйте внутреннюю часть.
7. Экранируйте содержимое в одну строку командой или [сайтом](https://maytapi.com/ru/tools/json-escaper-unascaper)
8. Изменить переменную окружения `SERVICE_ACCOUNT_KEY` на содержимое JSON (должно быть в **одну** строчку)
9. Зайти в JSON файл и скопировать поле `client_email` в формате `sheetsadapter@circular-nova...`
10. Создать гугл таблицу и включить доступ для сервисного аккаунта (Аналогично с обычным email)
11. Копируем ID таблицы (из URL) формата `1ybtXpo46dm25zwYf1mUbLqgihROQNCC...` и записываем в переменную `SHEETS_SPREADSHEET_ID`
12. Создаем листы в талице и записываем их названия в переменные `SHEETS_STUDENTS_SHEET` и `SHEETS_MASTER_LOG_SHEET`

## Использование

```python
from sheetsAdapter import SheetsAdapter
from datetime import datetime

sa =SheetsAdapter()

print(sa.get_student_by_id([1234567890, 1234567891])) # получаем данные стажеров

sa.update_student_field([
    {"id": 12319474539, "field": "Name", "new_value": "Иван"},
    {"id": 12384915718, "field": "Mentor", "new_value": "Андрeй"}
])  # обновим имена стажера на Ивана, ментора на Андрея

sa.append_to_master_log([
    {"ts": datetime.now().isoformat(),"actor":"Ai_bot", "user_telegram_id": 1234567890, "action": "Сообщение", "details": "Привет, я бот-ассистент"}
])   # сохраним лог в Google Sheets таблице
```

**Все функции имеют исчерпывающую документацию, воспользуйтесь** `ctrl+space` **для дополнительной информации по каждой из предстваленных функций**

## Иснтрукция по ротации ключей

### Списки используемых ключей

Ключи хранятся в переменной окружения контейнера и в Github secrets.
Ключи автоматически **удаляются** при их замене

1. Адаптеры Google
    - `SERVICE_ACCOUNT_KEY` - внутрянная часть JSON файла с ключами для Google Cloud Service Account

2. Telegramm bot
    - `TELEGRAM_BOT_TOKEN` - ключ для Telegramm bot'а

3. LLM агента
    - `OPENAI_API_KEY` - ключ для OpenAI API

4. Docker (если используется приватный репозиторий)
    - `DOCKERHUB_USERNAME` - имя пользователя
    - `DOCKERHUB_TOKEN` - ключ для Docker Hub

5. Render (Для CD пайплайна)
    - `RENDER_API_KEY` - ключ для Render API

### Ротация ключей

1. [Google](#замена-ключей-адаптера-google)
2. [Telegramm bot](#замена-ключей-telegramm)
3. [OpenAI](#замена-ключей-openai)
4. [Docker Hub](#замена-ключей-docker-hub)
5. [Render](#замена-ключей-render)

---

#### Замена ключей адаптера Google

[Инструкция по получению ключа](#где-получить-api-как-дать-доступ-к-google-sheets)

Скопируйте содержимое JSON файла и представьте его в виде 1 строки (например использовать [Парсер JSON](https://jsononline.net/ru/json-parser)). Посместите ваш полученный json и укажите его в переменную окружения и в GithubSecrets и в  под именем `SERVICE_ACCOUNT_KEY`

---

#### Замена ключей Telegramm

Обратитесь к `@BotFather` и создайте вашего бота.

Скопируйте токен и поместите его в GithubSecrets и в переменную окружения под именем `TELEGRAM_BOT_TOKEN`

---

#### Замена ключей OpenAI

Обратитесь к [OpenAI](https://platform.openai.com/account/api-keys) и создайте API ключ

Поместите токен в GithubSecrets и в переменную окружения под именем `OPENAI_API_KEY`

---

#### Замена ключей Docker Hub

Обратитесь к [Docker Hub](https://app.docker.com/) перейдите во вкладку `Settings` -> `Personal access tokens` и создайте ключ на `Read & Write`, скопируйте содержимое ключа в `DOCKERHUB_TOKEN`, а имя вашего аккаунта в `DOCKERHUB_USERNAME`

---

#### Замена ключей Render

Обратитесь к [Render Docs API setup](https://render.com/docs/api) и создайте API ключ. Содержимое ключа сохраните в GithubSecrets и в переменную окружения под именем `RENDER_API_KEY`

## Трассировка и логгирование событий

Логика логирования сообщений находится в файле `telemetry\telemetry_logger.py`, логгирование срабатывает на все объекты `logging`, вызванные внутри проекта в формате

Для работы в переменной окружения `WORK_WITH_JSON_LOGS` укажите любое не `False` значение

```bash
INFO - Completed node: log_candidate_data # Прописанный человеком logging.info
{"timestamp": "2025-09-16T16:12:30.816304", "level": "INFO", "logger": "langgraph", "message": "Completed node: log_candidate_data", "trace_id": "049b3074936604486f5202bf4eccef3f", "span_id": "b910ad3928819159", "node_name": "log_candidate_data"} # Сгенерированное событие
```

### Jaeger быстрая интеграция

Для получения дополнительной информации по событиям (время и последовательность вызовов, наблюдаемымие ошибки) можно подключить Jaeger и отслеживать трассировки

1. Установите `Docker`
2. Запустите Jaeger через `Docker`

Загрузка образа

```bash
docker pull jaegertracing/all-in-one:latest
```

Запуск на портах по умолчанию

```bash
docker run -d --name jaeger \
  -p 5775:5775/udp \
  -p 6831:6831/udp \
  -p 6832:6832/udp \
  -p 5778:5778 \
  -p 16686:16686 \
  -p 14268:14268 \
  -p 14250:14250 \
  -p 9411:9411 \
  jaegertracing/all-in-one:latest
```

3. В переменной окружения `WORK_WITH_TELEMETRY` укажите любое не `False` значение

4. Перейдите на `http://localhost:16686/` и запустите код

#### Jaeger подключение дополнительных узлов трассирования

Для выборочного трассиования созданы декораторы в пакетах `telemetry\error_tracker.py` и  `telemetry\node_tracer.py`

- Функции (Не `Langraph` узлы)

```python
from telemetry.error_tracker import track_error, with_retry

@track_error("function_to_trace") # Без retry логики при возникновении ошибок 
def get_student_by_id():
    pass

@track_error()
@with_retry() # С retry логикой при возникновении ошибок
def get_student_by_id():
    pass
```

При использовании `@track_error` для корректной обработки ошибок, **НЕ НУЖНО** реализовывать try except логику. Все ошибки автоматически перехватываются и отправляются в Jaeger/логгер

- `Langraph` узлы

```python
from telemetry.node_tracer import trace_node

@trace_node(
        'send_intro_message',
        'Intro Agent',
        'Send intro message'
        )
def send_intro_message(state: IntroAgentState) -> IntroAgentState:
    try:
        pass
    except Exception as e:
        raise ValueError(f"Ошибка в send_intro_message: {str(e)}") # Можно реализовывать свою логику try except
```

## Диагностические эндпоинты

Для быстрых проверок без доступа к Google Sheets доступны два эндпоинта:

- `/state?user_id=` — текущая стадия, флаги, последние сообщения
- `/logs?limit=50` — последние события Master_Log

Оба эндпоинта защищены Basic Auth и имеют ограничение по количеству запросов (rate-limit).

### Примеры curl

#### 1. Успешный запрос с авторизацией

```bash
curl -u username:password "http://127.0.0.1:8000/state?user_id=1234567890"
curl -u username:password "http://127.0.0.1:8000/logs?limit=10"
```

#### 2. Попытка запроса без авторизации (должно вернуть 401)

```bash
curl -u "http://127.0.0.1:8000/state?user_id=1234567890"
curl -u "http://127.0.0.1:8000/logs?limit=10"
```

#### 3. Превышение лимита запросов (должно вернуть 429)

Лимиты: для dev – 100/minute, для prod – 5/minute

```bash
for i in {1..6}; do
  curl -u username:password "http://127.0.0.1:8000/state?user_id=1234567890"
done
```

Первые 5 запросов пройдут успешно, 6-й вернёт 429 "Too many requests". Аналогично для /logs с лимитом 5/minute.

## Ежедневные отчеты по стоимости. Алерты по стоиомсти

Программа автоматически считает стоимость вызовов LLM и отправляет отчеты.

- Агрегатор раз в 5 минут (по умолчанию). Проверяет лимит на бюджет и при превышении уведомляет вас в Telegram / Slack
- Ежедневный отчет в Google Sheets по каждой модели

### Настройка отчетов и уведомлений

отредайтируйте ваш файл `.env` и укажите следующие переменные:

- `LLM_LOG_DIR` = Ваш путь к файлу логов (`logs/llm_calls.jsonl`)
- `SHEETS_LOG_LLM_COSTS` = Создайте лист логов и занесите имя листа сюда
- `SHEETS_LOGSHEET_ID` = Копируем ID таблицы (из URL) формата `1ybtXpo46dm25zwYf1mUbLqgihROQNCC...` и записываем в переменную `SHEETS_SPREADSHEET_ID`
- `BUDGET_CHAT_ID` = Получаем ID чата для уведомлений (перейдите в чат с ботом) и записываем в переменную
- `BUDGET_MAX` = Бюджет на день (в USD)

#### Добавление уведомлений в SLACK (опционально)

- `SLACK_WEBHOOK` = Ваш webhook для Slack

1. Создайте Slack Workspace (если нет)

    Перейдите на slack.com

    Нажмите "Create a workspace"

    Следуйте инструкциям

2. Перейдите на api.slack.com/apps

    Нажмите "Create New App"

    Выберите "From scratch"

    Введите название приложения (например "Budget Alerter")

    Выберите workspace где будет работать приложение

    Нажмите "Create App"

3. Включите Incoming Webhooks

    В меню слева выберите "Incoming Webhooks"

    Переключите тумблер в положение "On"

    Нажмите "Add New Webhook to Workspace"

    Скопируйте URL в поле "Webhook URL"

## Дополнительнавя информация по алаптерам

### Drive диск адаптер

Для корректной работы drive disk адаптера, необходимо чсоздать json token.

```bash
python create_google_oauth_token.py
```

Следуйте по ссылке, выберете аккаунт для интеграции и согласитесь на необходимые доступы.

После процедуры, вас перекинет по ссылке `http://localhost:8080/?code=4/0AVGzR1...`. После ключевого слова `code=` идет код, который необходимо вставить в консоль
Токен создан, можно пользоваться приложением
