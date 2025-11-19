from pydantic_settings import BaseSettings
from pydantic import ConfigDict


class Settings(BaseSettings):
    OPENAI_API_KEY: str
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_DEFAULT_MODEL: str = "gpt-4.1-mini"
    OPENAI_FALLBACK_MODEL: str = "gpt-4o-mini"
    OPENAI_VISION_MODEL: str = "gpt-4o-mini"
    OPENAI_TIMEOUT_S: int = 60  # Increased timeout
    OPENAI_MAX_RETRIES: int = 3
    OPENAI_ORG: str | None = None

    GOOGLE_CREDENTIALS_PATH: str
    GOOGLE_CREDENTIALS: str
    SERVICE_ACCOUNT_KEY: str
    SHEETS_SPREADSHEET_ID: str
    SHEETS_STUDENTS_SHEET: str
    SHEETS_MASTER_LOG_SHEET: str
    SHEETS_INTERVIEWS_SHEET: str

    PROJECT_EXAMPLES_DOC_ID: str

    APScheduler_DB_PATH: str
    AI_SUPERVISOR_DB_PATH: str
    TELEGRAM_BOT_TOKEN: str
    TECH_TASK_URL: str
    PASSWORD: str
    USERNAME: str
    WEBHOOK_TOKEN: str
    ENV: str = "prod"

    CLIENT_ID_JSON: str
    TOKEN_JSON: str
    DRIVE_TOKEN_JSON: str
    BOT_EMAIL: str
    SMTP_PASS: str

    # Telemetry
    UI_ENDPOINT: str
    OTLP_ENDPOINT: str
    OTEL_RESOURCE_ATTRIBUTES: str = "development"
    OTEL_SERVICE_NAME: str = "ai-assistant"
    WORK_WITH_TELEMETRY: str | None = "True"
    WORK_WITH_JSON_LOGS: str | None = "True"

    # LLM costs logs
    LLM_LOG_FILE_NAME: str
    LLM_LOG_DIR: str
    SHEETS_LOG_LLM_COSTS: str
    SHEETS_LOGSHEET_ID: str
    BUDGET_CHAT_ID: int
    BUDGET_MAX: float
    SLACK_WEBHOOK: str | None

    # Contracts/PDF
    CONTRACTS_DUCKDB_PATH: str = "data/contracts.duckdb"
    DRIVE_CONTRACTS_FOLDER_ID: str | None = None

    # Google Drive Template URLs
    GOOGLE_DRIVE_TEMPLATES_FOLDER_ID: str | None = None
    GOOGLE_DRIVE_OFFER_TEMPLATE_ID: str | None = None
    GOOGLE_DRIVE_SERVICE_AGREEMENT_TEMPLATE_ID: str | None = None

    # FIREFLIES
    FIREFLIES_EMAIL: str

    model_config = ConfigDict(env_file=".env")
    # EOD / Escalation
    EOD_HOUR: int
    EOD_ESCALATION_MINUTES: int
    EOD_MAX_PINGS: int


settings = Settings()
