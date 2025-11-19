import pytest
from concurrent.futures import ThreadPoolExecutor, as_completed
from random import randint
import time
import statistics
from datetime import datetime
from dependencies import get_sheets
from settings import settings
import gspread
import threading
import tempfile

adapter = get_sheets()
lock = threading.Lock()  

STUDENT_COUNT = 20  
UPDATES_PER_STUDENT = [1]


@pytest.mark.parametrize("updates_count", UPDATES_PER_STUDENT)
def test_load_parallel_chats(updates_count):
    student_ids = list(range(1, STUDENT_COUNT + 1))

    all_rows = adapter.get_student_by_id(student_ids)["interns"]
    student_ts = {s["id"]: s.get("last_update_ts", "") for s in all_rows}

    update_durations = []

    def chat_thread(student_id):
        local_success = 0
        for _ in range(updates_count):
            start = datetime.now()
            try:
                new_flag = f"flag_{randint(1, 100)}"

                with lock:
                    last_ts = student_ts.get(student_id, "")

                adapter.update_student_field([{
                    "id": student_id,
                    "field": "Flags",
                    "new_value": new_flag,
                    "last_update_ts": last_ts
                }])

                with lock:
                    student_ts[student_id] = datetime.now().replace(microsecond=0).isoformat()

                local_success += 1
            except Exception as e:
                print(f"Unexpected error for student {student_id}: {e}")

            duration = (datetime.now() - start).total_seconds()
            update_durations.append(duration)

        return local_success

    results = []
    with ThreadPoolExecutor(max_workers=STUDENT_COUNT) as executor:
        futures = [executor.submit(chat_thread, sid) for sid in student_ids]
        for future in as_completed(futures):
            results.append(future.result())

    total_success = sum(results)
    print(f"Total successful updates: {total_success} for {STUDENT_COUNT} students.")

    if update_durations:
        p50 = statistics.median(update_durations)
        p95 = statistics.quantiles(update_durations, n=100)[94]
        print(f"P50 update time: {p50:.3f}s, P95 update time: {p95:.3f}s")

    for res in results:
        assert res > 0
