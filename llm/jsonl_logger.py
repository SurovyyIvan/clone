import os
from datetime import datetime
import json
import logging
from settings import settings

logger = logging.getLogger(__name__)

LLM_LOG_FILE_NAME = settings.LLM_LOG_FILE_NAME

class JSONLLogger:
    def __init__(self):
        self.log_dir = "logs/"
        os.makedirs(self.log_dir, exist_ok=True)

    def _get_log_file_path(self) -> str:
        """Get current day's log file path"""
        return os.path.join(self.log_dir, LLM_LOG_FILE_NAME)

    def log_call(self, data: dict) -> None:
        """Log LLM call to JSONL file"""
        try:
            log_data = {
                "timestamp": datetime.now().isoformat(),
                **data
            }
            log_file = self._get_log_file_path()
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(log_data, ensure_ascii=False) + "\n")

            logger.info(f"Logs saved to {log_file}")
        except Exception as e:
            logger.error(f"Failed to write to JSONL log: {e}")
