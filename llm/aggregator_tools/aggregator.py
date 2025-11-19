from settings import settings
import json
import os
from typing import List, Dict, Any

LLM_LOG_FILE_NAME = settings.LLM_LOG_FILE_NAME


class LLMLogProcessor:
    def __init__(self):
        self.log_dir = f"logs/{LLM_LOG_FILE_NAME}"
        self._validate_log_path()

    def _validate_log_path(self) -> None:
        """Проверяет существование файла логов"""
        if not os.path.exists(self.log_dir):
            raise FileNotFoundError(f"Log file not found: {self.log_dir}")
        if os.path.isdir(self.log_dir):
            raise IsADirectoryError(
                f"LLM_LOG_DIR should be a file, not directory: {self.log_dir}"
            )

    def read_jsonl_file(self, since_timestamp: str = None) -> list:
        """
        Read JSONL file in the logs directory since previous instance

        pararms:
            since_timestamp: timestamp to read from
        """

        entries = []
        with open(f"logs/{LLM_LOG_FILE_NAME}", "r") as f:
            for line in f:
                data = json.loads(line.strip())

                if not since_timestamp or data["timestamp"] > since_timestamp:
                    entries.append(data)

        return entries

    def aggregate_llm_calls(self, jsonLs: list) -> dict:
        """
        Aggregate LLM calls from all JSONL files in the LLM_LOG_DIR

        params:
        jsonLs: list of JSONL files
        """

        stats = {}

        for entry in jsonLs:
            model = entry["model"]
            if model not in stats:
                stats[model] = {
                    "total_calls": 0,
                    "total_cost_usd": 0,
                    "total_tokens": 0,
                    "total_prompt_tokens": 0,
                    "total_completion_tokens": 0,
                    "errors": 0,
                    "successes": 0,
                }
            stats[model]["total_calls"] += 1
            stats[model]["total_cost_usd"] += entry["cost_usd"]
            stats[model]["total_tokens"] += entry["total_tokens"]
            stats[model]["total_prompt_tokens"] += entry["prompt_tokens"]
            stats[model]["total_completion_tokens"] += entry["completion_tokens"]

            if entry["error_message"]:
                stats[model]["errors"] += 1
            else:
                stats[model]["successes"] += 1

        return stats


def clear_logs():
    with open(f"logs/{LLM_LOG_FILE_NAME}", "w") as f:
        pass


# Функции для обратной совместимости
def read_jsonls_files(since_timestamp: str = None) -> list:
    processor = LLMLogProcessor()
    return processor.read_jsonl_file(since_timestamp)


def aggregate_llm_calls(jsonl_entries: list) -> dict:
    processor = LLMLogProcessor()
    return processor.aggregate_llm_calls(jsonl_entries)
