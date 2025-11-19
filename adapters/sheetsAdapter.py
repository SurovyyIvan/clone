# adapters/sheets_adapter.py
"""
Unified SheetsAdapter — аккуратно объединённая версия.

Примечания:
 - Проверьте соответствие номеров колонок (field_map) и заголовков в вашей Google Sheet.
 - В settings должны быть переменные (или используйте fallback):
     SERVICE_ACCOUNT_KEY, SHEETS_SPREADSHEET_ID, SHEETS_STUDENTS_SHEET,
     SHEETS_MASTER_LOG_SHEET, SHEETS_INTERVIEWS_SHEET, SHEETS_LOGSHEET_ID, SHEETS_LOG_LLM_COSTS
"""

import tempfile
import time
import random
import threading
import logging
from datetime import datetime as _dt
from typing import List, Dict, Any, Optional

import gspread

from adapters.stage_aliases import normalize_stage

# dict of row names and cols
FIELD_MAP_INTERNS = {
    "id": 1,
    "name": 2,
    "mentor": 3,
    "stage": 4,
    "status": 5,
    "lastactivity": 6,
    "flags": 7,
    "answer_link": 8,
    "cv_link": 9,
    "linkedin_link": 10,
    "is_ready_for_task": 11,
    "message_history": 12,
    "chat_id": 13,
    "mentor_id": 14,
    "interview_event_id": 15,
    "interview_start_time": 16,
    "transcript": 17,
    "ai_report": 18,
    "head_verdict": 19,
    "head_verdict_reason": 20,
    "pipeline_stage": 21,
    "last_log_ts": 22,
    "student_feedback": 23,
    "last_update_ts": 24,
    "summary": 25,
    "needs_human": 26,
    "head_feedback": 27,
    "user_role": 28,
    "interaction_stage": 29,
    # ------
    "is_mocking": 50,
}

# Try to import actual project settings; otherwise provide a minimal fallback.
try:
    from settings import settings
except Exception:

    class settings:  # type: ignore
        SERVICE_ACCOUNT_KEY = None
        SHEETS_SPREADSHEET_ID = None
        SHEETS_STUDENTS_SHEET = "Students"
        SHEETS_MASTER_LOG_SHEET = "Master_Log"
        SHEETS_INTERVIEWS_SHEET = "Interviews"
        SHEETS_LOGSHEET_ID = None
        SHEETS_LOG_LLM_COSTS = "LLM_Costs"
        SHEETS_WS_TTL_SECONDS = 30
        SHEETS_ROWS_CACHE_TTL = 5
        SHEETS_CONTRACTS_SHEET = "Contract"


# telemetry decorators optional: if available, use them; else noop wrappers
try:
    from telemetry.error_tracker import track_error, with_retry
except Exception:

    def track_error(*a, **k):
        def _d(fn):
            return fn

        return _d

    def with_retry(*a, **k):
        def _d(fn):
            return fn

        return _d


# Optional MeetingRequest typing
try:
    from reqs import MeetingRequest
except Exception:

    class MeetingRequest:  # type: ignore
        def __init__(
            self,
            event_id: str = None,
            student_id: Any = None,
            start=None,
            end=None,
            attendees=None,
            title: str = None,
        ):
            self.event_id = event_id
            self.student_id = student_id
            self.start = start
            self.end = end
            self.attendees = attendees or []
            self.title = title


logger = logging.getLogger(__name__)


class SheetsAdapter:
    """
    SheetsAdapter:
      - temp file for service account JSON
      - cached gspread client / worksheet metadata with TTL
      - cached rows (short TTL) to reduce read QPS and avoid 429
      - exponential backoff with jitter for rate limits
      - batch_update for writes
      - optimistic locking via last_update_ts (optional)
    """

    def __init__(self):
        json_string = getattr(settings, "SERVICE_ACCOUNT_KEY", None)
        self.SHEETS_TRIOS_SHEET = getattr(settings, "SHEETS_TRIOS_SHEET", "Trios")
        self.SHEETS_SLOTS_SHEET = getattr(settings, "SHEETS_SLOTS_SHEET", "Slots")
        self.SHEETS_EOD_TICKETS_SHEET = getattr(
            settings, "SHEETS_EOD_TICKETS_SHEET", "EOD_Tickets"
        )
        if not json_string:
            raise RuntimeError("SERVICE_ACCOUNT_KEY not found in settings")

        # write temporary JSON file for gspread
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as tf:
            tf.write(json_string)
            self._service_account_file = tf.name

        # sheet identifiers / names
        self.SHEETS_SPREADSHEET_ID = getattr(settings, "SHEETS_SPREADSHEET_ID", None)
        self.SHEETS_STUDENTS_SHEET = getattr(
            settings, "SHEETS_STUDENTS_SHEET", "Students"
        )
        self.SHEETS_MASTER_LOG_SHEET = getattr(
            settings, "SHEETS_MASTER_LOG_SHEET", "Master_Log"
        )
        self.SHEETS_INTERVIEWS_SHEET = getattr(
            settings, "SHEETS_INTERVIEWS_SHEET", "Interviews"
        )
        self.SHEETS_LOGSHEET_ID = getattr(settings, "SHEETS_LOGSHEET_ID", None)
        self.SHEETS_LOG_LLM_COSTS = getattr(
            settings, "SHEETS_LOG_LLM_COSTS", "LLM_Costs"
        )
        self.SHEETS_CONTRACTS_SHEET = getattr(
            settings, "SHEETS_CONTRACTS_SHEET", "Contract"
        )

        if not self.SHEETS_SPREADSHEET_ID:
            raise RuntimeError("SHEETS_SPREADSHEET_ID not found in settings")

        # caches and TTLs
        self._gc = None
        self._sh = None
        self._ws = None
        self._ws_last_refresh = 0.0
        self._ws_ttl = float(getattr(settings, "SHEETS_WS_TTL_SECONDS", 30))

        self._rows_cache: Dict[str, List[List[str]]] = {}
        self._rows_cache_ts: Dict[str, float] = {}
        self._rows_cache_ttl = float(getattr(settings, "SHEETS_ROWS_CACHE_TTL", 5))

        # lock for serialized access
        self._lock = threading.Lock()

    # ---------------- low-level helpers ----------------

    def _create_gc(self):
        """Create cached gspread client"""
        if self._gc is not None:
            return self._gc
        try:
            self._gc = gspread.service_account(filename=self._service_account_file)
            return self._gc
        except Exception as e:
            logger.exception("Failed to create gspread client: %s", e)
            self._gc = None
            return None

    def _get_worksheet(self, sheet_name: str):
        """Return worksheet with metadata caching and rate-limit backoff"""
        now = time.time()
        if (
            self._ws
            and (now - self._ws_last_refresh) < self._ws_ttl
            and getattr(self._ws, "title", None) == sheet_name
        ):
            return self._ws

        gc = self._create_gc()
        if gc is None:
            raise RuntimeError("gspread client not available")

        attempt = 0
        max_attempts = 6
        last_err = None
        while attempt < max_attempts:
            try:
                sh = gc.open_by_key(self.SHEETS_SPREADSHEET_ID)
                ws = sh.worksheet(sheet_name)
                self._sh = sh
                self._ws = ws
                self._ws_last_refresh = time.time()
                return ws
            except Exception as e:
                last_err = e
                serr = str(e)
                if (
                    "429" in serr
                    or "Quota exceeded" in serr
                    or "rateLimitExceeded" in serr
                ):
                    backoff = (2**attempt) + random.uniform(0, 1.0)
                    logger.warning(
                        "Sheets API rate limit detected (attempt %d/%d). Backoff %.1fs. Error: %s",
                        attempt + 1,
                        max_attempts,
                        backoff,
                        serr,
                    )
                    time.sleep(backoff)
                    attempt += 1
                    # clear caches so next attempt rebuilds fresh state
                    self._rows_cache_ts[sheet_name] = 0
                    self._ws_last_refresh = 0
                    continue
                logger.exception(
                    "Error opening spreadsheet/worksheet (attempt %d/%d): %s",
                    attempt + 1,
                    max_attempts,
                    e,
                )
                time.sleep(1 + random.uniform(0, 0.5))
                attempt += 1
                continue

        raise RuntimeError("Failed to get worksheet after retries: " + str(last_err))

    def _get_rows_cached(
        self,
        force_refresh: bool = False,
        sheet_name: str = settings.SHEETS_STUDENTS_SHEET,
    ) -> List[List[str]]:
        """Return cached ws.get_all_values() (short TTL) to reduce read QPS."""
        now = time.time()
        if (
            not force_refresh
            and sheet_name in self._rows_cache
            and (now - self._rows_cache_ts[sheet_name]) < self._rows_cache_ttl
        ):
            return self._rows_cache[sheet_name]

        ws = self._get_worksheet(sheet_name)
        rows = ws.get_all_values()
        self._rows_cache[sheet_name] = rows
        self._rows_cache_ts[sheet_name] = time.time()
        return rows

    def _col_letter(self, col_idx: int) -> str:
        """1-based column index to letter (A,B,...)"""
        result = ""
        n = col_idx
        while n > 0:
            n, rem = divmod(n - 1, 26)
            result = chr(65 + rem) + result
        return result

    # ---------------- external API methods ----------------
    def _get_row_values(self, row: list) -> dict:
        """Simply get dict of values from row"""

        def safe_get(row: list, index: int) -> str | None:
            try:
                return row[index]
            except IndexError as e:
                logger.exception(f"IndexError in get_row_values: {e}")
                return None

        return {
            key: safe_get(row, col - 1)  # обращение по индексу
            for key, col in FIELD_MAP_INTERNS.items()
        }

    @track_error()
    def get_student_by_id(
        self,
        telegram_ids: List[int],
        max_retries: int = 3,
        delay: float = 1,
        dump_all_candidates: bool = False,
    ) -> Dict[str, Any]:
        """
        Получает запись(и) стажёра(ов) по списку telegram_ids.
        Возвращает {"interns": [...], "total": N} или {} если не найдено.
        """

        with self._lock:
            for attempt in range(max_retries):
                try:
                    rows = self._get_rows_cached(force_refresh=(attempt > 0))
                    students: List[Dict[str, Any]] = []

                    for row in rows:
                        if not row:
                            continue

                        # chat_id -> column M (0-based 12), mentor_id -> column N (0-based 13)
                        is_candidate = (
                            len(row) > 12
                            and row[12]
                            and str(row[12]).strip().lstrip("-").isdigit()
                            and int(row[12]) in telegram_ids
                            or dump_all_candidates
                        )
                        is_head = (
                            len(row) > 13
                            and row[13]
                            and str(row[13]).strip().lstrip("-").isdigit()
                            and int(row[13]) in telegram_ids
                        )

                        if is_candidate or is_head:
                            user_role = "candidate" if is_candidate else "head"

                        students.append(self._get_row_values(row))

                    if not students:
                        return {}
                    return {"interns": students, "total": len(students)}
                except Exception as e:
                    serr = str(e)
                    logger.error("Error retrieving student information: %s", serr)
                    # handle rate-limit specially
                    if (
                        "429" in serr
                        or "Quota exceeded" in serr
                        or "rateLimitExceeded" in serr
                    ):
                        time.sleep(delay)
                        delay *= 2
                        self._rows_cache_ts[self.SHEETS_STUDENTS_SHEET] = 0
                        self._ws_last_refresh = 0
                        continue
                    time.sleep(delay)
                    delay *= 2
                    continue

            logger.error("Max retries exceeded. Returning empty.")
            return {}

    @track_error()
    @with_retry()
    def update_student_field(
        self, items: List[Dict[str, Any]], max_retries: int = 3, delay: float = 1
    ) -> bool:
        """
        Обновляет поля студентов.

        items: [{'id': <value_in_A_or_rownum>, 'field': <logical_field_name>, 'new_value': ... , 'last_update_ts': optional}, ...]
        """
        with self._lock:
            # logical name -> 1-based column index (update if your sheet has different layout)

            field_dict_lower = {k.lower(): v for k, v in FIELD_MAP_INTERNS.items()}

            for attempt in range(max_retries):
                try:
                    ws = self._get_worksheet(self.SHEETS_STUDENTS_SHEET)
                    rows = self._get_rows_cached(force_refresh=(attempt > 0))
                    row_count = len(rows)
                    batch_requests: List[Dict[str, Any]] = []
                    any_success = False

                    for item in items:
                        raw_id = item.get("id")
                        field_raw = item.get("field")
                        new_value = item.get("new_value", "")
                        expected_ts = item.get("last_update_ts")

                        if field_raw is None:
                            logger.warning(
                                "update_student_field: missing 'field' in item %s", item
                            )
                            continue

                        field_key = str(field_raw).strip().lower()
                        if field_key not in field_dict_lower:
                            logger.warning(
                                "update_student_field: unsupported field '%s'",
                                field_raw,
                            )
                            continue

                        col_idx = field_dict_lower[field_key]

                        # find row by multiple strategies
                        found_row = None
                        if raw_id is not None:
                            raw_str = str(raw_id).strip()
                            # 1) exact string match in column A
                            for ridx, row in enumerate(rows, start=1):
                                if not row:
                                    continue
                                colA = str(row[0]).strip() if len(row) > 0 else ""
                                if colA == raw_str:
                                    found_row = ridx
                                    break
                            # 2) if raw_id numeric and in row range -> treat as row index
                            if not found_row:
                                try:
                                    raw_int = int(raw_id)
                                    if 1 <= raw_int <= row_count:
                                        found_row = raw_int
                                except Exception:
                                    pass
                            # 3) numeric equality compare
                            if not found_row:
                                try:
                                    for ridx, row in enumerate(rows, start=1):
                                        if not row:
                                            continue
                                        colA = row[0]
                                        if (
                                            str(colA).strip().lstrip("-").isdigit()
                                            and str(raw_id)
                                            .strip()
                                            .lstrip("-")
                                            .isdigit()
                                        ):
                                            if int(str(colA).strip()) == int(
                                                str(raw_id).strip()
                                            ):
                                                found_row = ridx
                                                break
                                except Exception:
                                    pass

                        if not found_row:
                            logger.info(
                                "update_student_field: no row found for id=%s field=%s — skipping",
                                raw_id,
                                field_raw,
                            )
                            continue

                        # optimistic locking check if provided
                        if expected_ts is not None:
                            last_update_col = field_dict_lower.get("last_update_ts")
                            if last_update_col:
                                current_val = (
                                    rows[found_row - 1][last_update_col - 1]
                                    if len(rows[found_row - 1]) >= last_update_col
                                    else None
                                )
                                if str(current_val) != str(expected_ts):
                                    raise ValueError(
                                        f"Last update timestamp conflict for id={raw_id} (expected={expected_ts} current={current_val})"
                                    )

                        # prepare batch request for field cell
                        col_letter = self._col_letter(col_idx)
                        cell_range = f"{col_letter}{found_row}:{col_letter}{found_row}"
                        batch_requests.append(
                            {"range": cell_range, "values": [[new_value]]}
                        )

                        # update last_update_ts metadata cell if present
                        last_update_col = field_dict_lower.get("last_update_ts")
                        if last_update_col:
                            cell_range_ts = f"{self._col_letter(last_update_col)}{found_row}:{self._col_letter(last_update_col)}{found_row}"
                            batch_requests.append(
                                {
                                    "range": cell_range_ts,
                                    "values": [
                                        [_dt.now().replace(microsecond=0).isoformat()]
                                    ],
                                }
                            )

                        any_success = True

                    if not batch_requests:
                        logger.info(
                            "update_student_field: nothing to update (no batch requests)."
                        )
                        return False

                    ws.batch_update(batch_requests)
                    # invalidate rows cache so next read is fresh
                    self._rows_cache_ts[self.SHEETS_STUDENTS_SHEET] = 0
                    return any_success

                except Exception as e:
                    serr = str(e)
                    logger.error(
                        "Error updating student information (attempt %d): %s",
                        attempt + 1,
                        serr,
                    )
                    if (
                        "429" in serr
                        or "Quota exceeded" in serr
                        or "rateLimitExceeded" in serr
                    ):
                        time.sleep(delay)
                        delay *= 2
                        self._rows_cache_ts[self.SHEETS_STUDENTS_SHEET] = 0
                        self._ws_last_refresh = 0
                        continue
                    time.sleep(delay)
                    delay *= 2
                    continue

            logger.error("Max retries exceeded. Returning False.")
            return False

    @track_error()
    @with_retry()
    def append_to_master_log(self, items: List[Dict[str, Any]]) -> bool:
        """Append rows to Master_Log using batch_update"""
        with self._lock:
            for attempt in range(3):
                try:
                    ws = self._get_worksheet(self.SHEETS_MASTER_LOG_SHEET)
                    all_values = ws.get_all_values()
                    log_row = len(all_values) + 1
                    requests: List[Dict[str, Any]] = []
                    for item in items:
                        ts = item.get("ts") or _dt.now().isoformat()
                        actor = item.get("actor")
                        user_telegram_id = item.get("user_telegram_id")
                        action = item.get("action")
                        details = item.get("details", "")
                        requests.extend(
                            [
                                {"range": f"A{log_row}", "values": [[ts]]},
                                {"range": f"B{log_row}", "values": [[actor]]},
                                {
                                    "range": f"C{log_row}",
                                    "values": [[str(user_telegram_id)]],
                                },
                                {"range": f"D{log_row}", "values": [[action]]},
                                {"range": f"E{log_row}", "values": [[details]]},
                            ]
                        )
                        log_row += 1

                    ws.batch_update(requests)
                    return True
                except Exception as e:
                    serr = str(e)
                    logger.error(
                        "Error appending log message (attempt %d): %s",
                        attempt + 1,
                        serr,
                    )
                    if (
                        "429" in serr
                        or "Quota exceeded" in serr
                        or "rateLimitExceeded" in serr
                    ):
                        time.sleep(1 + attempt)
                        continue
                    time.sleep(1 + attempt)
                    continue
            logger.error("Max retries exceeded while appending log. Returning False.")
            return False

    def get_master_log(
        self, limit: int = 50, max_retries: int = 3, delay: float = 1
    ) -> List[Dict[str, Any]]:
        """Return last `limit` rows from Master_Log"""
        with self._lock:
            for attempt in range(max_retries):
                try:
                    ws = self._get_worksheet(self.SHEETS_MASTER_LOG_SHEET)
                    rows = ws.get_all_values()
                    recent = rows[-limit:] if len(rows) > limit else rows
                    events: List[Dict[str, Any]] = []
                    for row in recent:
                        if not row or len(row) < 5:
                            continue
                        events.append(
                            {
                                "ts": row[0],
                                "actor": row[1],
                                "user_telegram_id": row[2],
                                "action": row[3],
                                "details": row[4],
                            }
                        )
                    return events
                except Exception as e:
                    serr = str(e)
                    logger.error(
                        "Error retrieving master log (attempt %d): %s",
                        attempt + 1,
                        serr,
                    )
                    if (
                        "429" in serr
                        or "Quota exceeded" in serr
                        or "rateLimitExceeded" in serr
                    ):
                        time.sleep(delay)
                        delay *= 2
                        continue
                    time.sleep(delay)
                    delay *= 2
            logger.error(
                "Max retries exceeded while retrieving master log. Returning empty list."
            )
            return []

    @track_error()
    @with_retry()
    def log_LLMCosts(self, data: dict, timestamp: str = None) -> None:
        """Log aggregated LLM costs into configured LLM sheet"""
        ts = timestamp or _dt.now().isoformat()
        if not self.SHEETS_LOGSHEET_ID:
            logger.warning("SHEETS_LOGSHEET_ID not configured; cannot log LLM costs")
            return
        try:
            gc = self._create_gc()
            sh = gc.open_by_key(self.SHEETS_LOGSHEET_ID)
            ws = sh.worksheet(self.SHEETS_LOG_LLM_COSTS)
        except Exception as e:
            logger.exception("Failed to open LLM costs sheet: %s", e)
            return

        MAX_ROWS = 1000
        log_row = 1
        while log_row <= MAX_ROWS:
            if ws.cell(log_row, 2).value is None:
                break
            log_row += 1
        else:
            raise Exception(f"Лимит строк ({MAX_ROWS}) исчерпан")

        requests = []
        current_row = log_row

        for model, current_data in data.items():
            requests.append(
                {
                    "range": f"A{current_row}:I{current_row}",
                    "values": [
                        [
                            ts,
                            model,
                            current_data.get("total_calls"),
                            current_data.get("total_cost_usd"),
                            current_data.get("total_tokens"),
                            current_data.get("total_prompt_tokens"),
                            current_data.get("total_completion_tokens"),
                            current_data.get("errors"),
                            current_data.get("successes"),
                        ]
                    ],
                }
            )
            current_row += 1

        if requests:
            ws.batch_update(requests)
        return

    @track_error()
    @with_retry()
    def add_meeting_info(self, req: MeetingRequest):
        """Add meeting row to Interviews sheet"""
        try:
            ws = self._get_worksheet(self.SHEETS_INTERVIEWS_SHEET)
            all_values = ws.get_all_values()
            existing_keys = [row[0] for row in all_values if row]
            if req.event_id in existing_keys:
                logger.warning(f"Meeting with event_id={req.event_id} already exists.")
                return False

            log_row = len(all_values) + 1
            requests = []
            requests.extend(
                [
                    {"range": f"A{log_row}", "values": [[req.event_id]]},
                    {"range": f"B{log_row}", "values": [[req.student_id]]},
                    {
                        "range": f"C{log_row}",
                        "values": [[req.start.isoformat() if req.start else ""]],
                    },
                    {
                        "range": f"D{log_row}",
                        "values": [[req.end.isoformat() if req.end else ""]],
                    },
                    {"range": f"E{log_row}", "values": [[", ".join(req.attendees)]]},
                    {"range": f"F{log_row}", "values": [[req.title]]},
                ]
            )
            ws.batch_update(requests)
            logger.info("Meeting added successfully to row %d.", log_row)
            return True
        except Exception as e:
            logger.exception("Failed to add meeting info: %s", e)
            return False

    @track_error()
    @with_retry()
    def update_meeting_info(self, req: MeetingRequest):
        """Update meeting row by event_id in Interviews sheet"""
        try:
            ws = self._get_worksheet(self.SHEETS_INTERVIEWS_SHEET)
            event_ids = ws.col_values(1)
            try:
                row_index = event_ids.index(req.event_id) + 1
            except ValueError:
                logger.error(
                    f"Meeting with event_id={req.event_id} not found in sheet."
                )
                return False

            requests = [
                {
                    "range": f"C{row_index}",
                    "values": [[req.start.isoformat() if req.start else ""]],
                },
                {
                    "range": f"D{row_index}",
                    "values": [[req.end.isoformat() if req.end else ""]],
                },
                {"range": f"E{row_index}", "values": [[", ".join(req.attendees)]]},
                {"range": f"F{row_index}", "values": [[req.title]]},
            ]
            ws.batch_update(requests)
            logger.info(
                "Meeting with event_id=%s updated in row %d.", req.event_id, row_index
            )
            return True
        except Exception as e:
            logger.exception("Failed to update meeting info: %s", e)
            return False

    @track_error()
    @with_retry()
    def save_trios(self, groups: List[Dict[str, Any]]) -> bool:
        """
        Сохраняет или обновляет несколько троек в листе TRIOS.
        groups: список словарей, каждый содержит:
            - trio_id (str)
            - mentor_chat_id (int)
            - members (list[str])
            - student_total_amount (int)
            - student_max_amount (int)
            - invite_link (str, optional)
        """
        try:
            ws = self._get_worksheet(self.SHEETS_TRIOS_SHEET)
            rows = ws.get_all_values()

            (TRIO_ID, MENTOR_ID, MEMBERS, TOTAL_AMOUNT, MAX_AMOUNT, INVITE_LINK) = (
                range(6)
            )

            # Словарь для быстрого поиска существующей строки по trio_id
            row_map = {}
            for i, r in enumerate(rows[1:], start=2):
                if len(r) > 0:
                    row_map[r[TRIO_ID]] = i
            batch_requests = []
            for group in groups:
                trio_id = str(group["trio_chat_id"])
                mentor_chat_id = group["mentor_chat_id"]
                members = group.get("members", [])
                student_total_amount = group["student_total_amount"]
                student_max_amount = group["student_max_amount"]
                invite_link = group.get("invite_link")

                target = row_map.get(trio_id, len(rows) + 1)
                if isinstance(members, str):
                    members_str = members
                else:
                    members_str = ",".join(members) if members else ""

                def rng(c):
                    col = self._col_letter(c + 1)
                    return f"{col}{target}:{col}{target}"

                batch_requests.extend(
                    [
                        {"range": rng(TRIO_ID), "values": [[str(trio_id)]]},
                        {"range": rng(MENTOR_ID), "values": [[str(mentor_chat_id)]]},
                        {"range": rng(MEMBERS), "values": [[members_str]]},
                        {
                            "range": rng(TOTAL_AMOUNT),
                            "values": [[str(student_total_amount)]],
                        },
                        {
                            "range": rng(MAX_AMOUNT),
                            "values": [[str(student_max_amount)]],
                        },
                    ]
                )

                if invite_link:
                    batch_requests.append(
                        {"range": rng(INVITE_LINK), "values": [[invite_link]]}
                    )

            if batch_requests:
                ws.batch_update(batch_requests)
                logger.info(f"Сохранено {len(groups)} тройки(ей) в листе TRIOS")
                return True
            return False
        except Exception as e:
            logger.exception(f"Ошибка при сохранении тройок: {e}")
            return False

    def get_trios(self):
        """
        Читает лист TRIOS и возвращает список словарей, описывающих тройки.

        Returns:
            list[dict]: Список, где каждый словарь содержит следующие ключи:
                - trio_id (str)
                - mentor_chat_id (int)
                - members (list[str])
                - student_total_amount (int)
                - student_max_amount (int)
                - invite_link (str)
        """
        ws = self._get_worksheet(self.SHEETS_TRIOS_SHEET)
        rows = ws.get_all_values()
        if not rows:
            logger.error("Sheets error: TRIOS sheet is empty.")
            return []

        data = rows[1:]
        out = []
        for r in data:
            if not r or len(r) < 2:
                continue

            def safe_strip(value):
                return value.strip() if value and value.strip() else None

            # Читаем столбцы
            # None если пусто
            trio_chat_id = safe_strip(r[0])
            mentor_chat_id = safe_strip(r[1])
            student_total_amount = safe_strip(r[3])
            student_max_amount = safe_strip(r[4])
            invite_link = safe_strip(r[5])

            members = []
            if len(r) > 2 and r[2]:
                members = [m.strip() for m in r[2].split(",") if m.strip()]

            if (
                not trio_chat_id
                or not mentor_chat_id.lstrip("-").isdigit()
                or not student_total_amount.isdigit()
                or not student_max_amount.isdigit()
            ):
                continue

            out.append(
                {
                    "trio_id": trio_chat_id,
                    "mentor_chat_id": int(mentor_chat_id),
                    "members": members,
                    "student_total_amount": int(student_total_amount),
                    "student_max_amount": int(student_max_amount),
                    "invite_link": invite_link,
                }
            )
        return out

    def get_slots(self, trio_id: str, day):
        """Возвращает слоты конкретной тройки на заданный день.
        Параметры: trio_id (str) — идентификатор тройки; day (date|str) — дата (преобразуется к ISO).
        Возвращает: list[dict] со slot_id, title, owner, closed (bool), notes.
        """
        day_iso = day.isoformat() if hasattr(day, "isoformat") else str(day)
        ws = self._get_worksheet(self.SHEETS_SLOTS_SHEET)
        rows = ws.get_all_values()
        if not rows:
            return []
        data = rows[1:]
        out = []
        for r in data:
            if not r or len(r) < 6:
                continue
            if (r[0] or "").strip() != day_iso:
                continue
            if (r[1] or "").strip() != trio_id:
                continue
            closed_raw = (r[5] or "").strip().lower()
            out.append(
                {
                    "slot_id": (r[2] or "").strip(),
                    "title": (r[3] or "").strip(),
                    "owner": (r[4] or "").strip(),
                    "closed": closed_raw in ("true", "1", "yes", "y", "да", "истина"),
                    "notes": (r[6] or "").strip() if len(r) > 6 else "",
                }
            )
        return out

    def upsert_eod_ticket(
        self,
        trio_id: str,
        day_iso: str,
        mentor_chat_id: int,
        status: str,
        ping_count: int = 0,
        ack_by: str | None = None,
    ) -> str:
        """Создаёт или обновляет EOD-тикет в листе TICKETS.
        Параметры: trio_id (str), day_iso (YYYY-MM-DD), mentor_chat_id (int), status (str), ping_count (int), ack_by (str|None).
        Возвращает: ticket_id (str) — идентификатор тикета (создаётся при необходимости).
        """
        ws = self._get_worksheet(self.SHEETS_EOD_TICKETS_SHEET)
        rows = ws.get_all_values()
        DATE, TRIO, MENTOR, STATUS, PING, TICKET, ACK_BY, ACK_AT = range(8)
        row_idx = None
        if rows and len(rows) > 1:
            for i, r in enumerate(rows[1:], start=2):
                if len(r) >= 2 and r[DATE] == day_iso and r[TRIO] == trio_id:
                    row_idx = i
                    break
        ticket_id = None
        if row_idx:
            old = rows[row_idx - 1]
            ticket_id = old[TICKET] if len(old) > TICKET and old[TICKET] else None
        if not ticket_id:
            import uuid

            ticket_id = f"{day_iso}:{trio_id}:{uuid.uuid4().hex[:6]}"
        target = row_idx or (len(rows) + 1)

        def rng(c):
            from_col = self._col_letter(c + 1)
            return f"{from_col}{target}:{from_col}{target}"

        ws.batch_update(
            [
                {"range": rng(DATE), "values": [[day_iso]]},
                {"range": rng(TRIO), "values": [[trio_id]]},
                {"range": rng(MENTOR), "values": [[str(mentor_chat_id)]]},
                {"range": rng(STATUS), "values": [[status]]},
                {"range": rng(PING), "values": [[str(int(ping_count))]]},
                {"range": rng(TICKET), "values": [[ticket_id]]},
                {"range": rng(ACK_BY), "values": [[ack_by or ""]]},
                {"range": rng(ACK_AT), "values": [[""]]},
            ]
        )
        return ticket_id

    def get_eod_ticket(self, trio_id: str, day_iso: str):
        """Ищет EOD-тикет по паре (дата, тройка).
        Параметры: trio_id (str), day_iso (YYYY-MM-DD).
        Возвращает: dict с полями date, trio_id, mentor_chat_id, status, pings_count, ticket_id, ack_by, ack_at или None.
        """
        ws = self._get_worksheet(self.SHEETS_EOD_TICKETS_SHEET)
        rows = ws.get_all_values()
        if not rows or len(rows) < 2:
            return None
        DATE, TRIO, MENTOR, STATUS, PING, TICKET, ACK_BY, ACK_AT = range(8)
        for r in rows[1:]:
            if len(r) < 6:
                continue
            if r[DATE] == day_iso and r[TRIO] == trio_id:
                return {
                    "date": r[DATE],
                    "trio_id": r[TRIO],
                    "mentor_chat_id": (
                        int(r[MENTOR]) if r[MENTOR].lstrip("-").isdigit() else None
                    ),
                    "status": r[STATUS],
                    "pings_count": int(r[PING]) if r[PING].lstrip("-").isdigit() else 0,
                    "ticket_id": r[TICKET],
                    "ack_by": r[ACK_BY] if len(r) > ACK_BY else None,
                    "ack_at": r[ACK_AT] if len(r) > ACK_AT else None,
                }
        return None

    def mark_day_closed(self, trio_id: str, day_iso: str, ack_by: str):
        """Помечает все слоты дня как закрытые и обновляет тикет (status=closed, ack_by, ack_at).
        Параметры: trio_id (str), day_iso (YYYY-MM-DD), ack_by (str) — кто подтвердил закрытие.
        Ничего не возвращает. Пишет изменения в оба листа (SLOTS и TICKETS).
        """
        # 1) закрываем все слоты дня
        ws_s = self._get_worksheet(self.SHEETS_SLOTS_SHEET)
        rows = ws_s.get_all_values()
        if rows and len(rows) > 1:
            req = []
            for i, r in enumerate(rows[1:], start=2):
                if len(r) >= 6 and r[0] == day_iso and r[1] == trio_id:
                    req.append({"range": f"F{i}:F{i}", "values": [["TRUE"]]})
            if req:
                ws_s.batch_update(req)

        # 2) меняем тикет на closed + ack_by/ack_at
        ws_t = self._get_worksheet(self.SHEETS_EOD_TICKETS_SHEET)
        rows_t = ws_t.get_all_values()
        DATE, TRIO = 0, 1
        target = None
        if rows_t and len(rows_t) > 1:
            for i, r in enumerate(rows_t[1:], start=2):
                if len(r) >= 2 and r[DATE] == day_iso and r[TRIO] == trio_id:
                    target = i
                    break
        from datetime import datetime as _dt, timezone as _tz

        now_iso = _dt.now(_tz.utc).replace(microsecond=0).isoformat()
        if not target:
            self.upsert_eod_ticket(trio_id, day_iso, 0, "closed", 0, ack_by)
        else:
            ws_t.batch_update(
                [
                    {"range": f"D{target}:D{target}", "values": [["closed"]]},
                    {"range": f"G{target}:G{target}", "values": [[ack_by]]},
                    {"range": f"H{target}:H{target}", "values": [[now_iso]]},
                ]
            )

        # end of file

    # ОБЩИЙ МЕТОД ДЛЯ ЧТЕНИЯ ДАННЫХ ИЗ ЛИСТА
    def get_student_data(
        self, student_id: str | int, sheet_name: str = settings.SHEETS_STUDENTS_SHEET
    ) -> dict[str, Any] | None:
        """
        Универсальный вариант get_student_by_id:
        - читает первую строку как заголовки
        - ищет студента по первому столбцу (ID)
        - возвращает dict с данными строки
        """
        rows = self._get_rows_cached(sheet_name=sheet_name)
        if not rows or len(rows) < 2:
            return None

        headers = [h.strip() for h in rows[0]]
        for r in rows[1:]:
            if not r or not any(r):
                continue
            sid = str(r[0]).strip()
            if sid == str(student_id).strip():
                return {
                    headers[i]: r[i] if i < len(r) else "" for i in range(len(headers))
                }

        return None

    # ОБЩИЙ МЕТОД ДЛЯ ОБНОВЛЕНИЯ ДАННЫХ В ЛИСТЕ
    def update_student_data(
        self,
        student_id: str | int,
        field_name: str,
        new_value: Any,
        sheet_name: str = settings.SHEETS_STUDENTS_SHEET,
    ) -> bool:
        """
        Универсальный вариант update_student_field:
        - ищет строку по первому столбцу (student_id)
        - обновляет ячейку по названию колонки (field_name)
        """
        ws = self._get_worksheet(sheet_name)
        rows = ws.get_all_values()

        if not rows or len(rows) < 2:
            return False

        headers = [h.strip() for h in rows[0]]
        if field_name not in headers:
            logging.error(
                f"[SheetsAdapter] Колонка '{field_name}' не найдена в листе '{sheet_name}'"
            )
            return False

        col_idx = (
            headers.index(field_name) + 1
        )  # +1 потому что индексы в Google Sheets начинаются с 1
        for i, r in enumerate(
            rows[1:], start=2
        ):  # начинаем с 2-й строки (после заголовка)
            sid = str(r[0]).strip()
            if sid == str(student_id).strip():
                ws.update_cell(i, col_idx, str(new_value))
                logging.info(
                    f"[SheetsAdapter] Обновлено поле '{field_name}' для студента {student_id} "
                    f"в листе '{sheet_name}': {new_value}"
                )
                return True

        logging.warning(
            f"[SheetsAdapter] Студент с id={student_id} не найден в листе '{sheet_name}'"
        )
        return False
