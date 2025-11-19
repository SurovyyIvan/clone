import pytest
import tempfile
import json
import hashlib
from datetime import datetime, timedelta
import pytest
import os
import tempfile
from hashlib import sha256

from data.memory.duckdb_store import DuckDBStore


@pytest.fixture(scope="function")
def temp_db():
    """Создает временную DuckDB БД для тестов"""
    tmpdir = tempfile.mkdtemp()
    db_path = os.path.join(tmpdir, "test_ai_supervisor.duckdb")
    db = DuckDBStore(db_path)
    yield db
    db.con.close()

# ----------------------------------------------------------------------
# EVENTS
# ----------------------------------------------------------------------
def test_insert_event_and_idempotency(temp_db):
    db = temp_db
    payload = {"status": "ok", "value": 42}

    # Первая вставка успешна
    inserted = db.write_event(student_id=1, agent="contract", action="passport_received", payload=payload)
    assert inserted is True

    # Повторная вставка с тем же payload не создаёт дубликат
    inserted2 = db.write_event(student_id=1, agent="contract", action="passport_received", payload=payload)
    assert inserted2 is False

    # Разный payload — создаёт новое событие
    payload2 = {"status": "ok", "value": 43}
    inserted3 = db.write_event(student_id=1, agent="contract", action="passport_received", payload=payload2)
    assert inserted3 is True

    payload3 = "today's a good day"
    inserted4 = db.write_event(student_id=1, agent="contract", action="passport_received", payload=payload3)
    assert inserted3 is True

    # Проверяем, что события записались
    events = db.events_analytics(agent="contract")
    assert any(e["event_count"] == 3 for e in events)
    assert all("passport_received" in e["action"] for e in events)


def test_hash_consistency(temp_db):
    db = temp_db
    payload = {"x": 1}
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    normalized1 = f"{1}:{"act"}:{payload_json.strip()}"
    hash1 = sha256(normalized1.encode("utf-8")).hexdigest()
    normalized2 = f"{1}:{"act"}:{payload_json.strip()}"
    hash2 = sha256(normalized2.encode("utf-8")).hexdigest()
    assert hash1 == hash2  # детерминированный hash


# ----------------------------------------------------------------------
# STATUSES
# ----------------------------------------------------------------------
def test_update_and_get_state(temp_db):
    db = temp_db
    updated = db.update_statе(123, "candidate_contract")
    assert updated is True
    status = db.current_state(123)
    assert status is not None
    assert status["stage"] == "candidate_contract"

    # обновляем
    updated1 = db.update_statе(123, "linear_onboarding")
    assert updated1 is True
    status2 = db.current_state(123)
    assert status2["stage"] == "linear_onboarding"
    assert status2["updated_ts"] >= status["updated_ts"]


# ----------------------------------------------------------------------
# REMINDERS
# ----------------------------------------------------------------------
def test_add_and_get_reminders(temp_db):
    db = temp_db
    now = datetime.now()
    due = now + timedelta(minutes=10)

    r1 = db.add_reminder("r1", 42, "sign_by", due, "active", {"text": "sign contract"})
    r2 = db.add_reminder("r2", 42, "read_by", due, "canceled", {"text": "read doc"})
    assert r1 is True
    assert r2 is True

    reminders = db.get_due_reminders(now + timedelta(minutes=15))
    assert any(r["id"] == "r1" for r in reminders)

    # обновляем статус
    updated = db.update_reminder_status("r1", "fired")
    assert updated is True

    reminders2 = db.get_due_reminders(now + timedelta(hours=1))
    assert len(reminders2) == 2


# ----------------------------------------------------------------------
# DOCUMENTS
# ----------------------------------------------------------------------
def test_upsert_and_list_documents(temp_db):
    db = temp_db
    doc_id = "doc123"
    student_id = 7
    kind = "passport_img"
    url = "https://example.com/passport1.jpg"
    version = 1

    db.upsert_document(doc_id, student_id, kind, url, version)
    docs = db.list_documents(student_id)
    assert len(docs) == 1

    # апдейт документа (новая версия)
    url2 = "https://example.com/passport2.jpg"
    db.upsert_document(doc_id, student_id, kind, url2, version + 1)

    docs2 = db.list_documents(student_id)
    assert docs2[0]["version"] == 2
    assert docs2[0]["url"] == url2


# ----------------------------------------------------------------------
# ANALYTICS / AUDIT
# ----------------------------------------------------------------------
def test_audit_query(temp_db):
    db = temp_db
    for i in range(3):
        db.write_event(
            student_id=100 + i,
            agent="contract",
            action="contract_drafted",
            payload={"version": i}
        )

    results = db.events_analytics(agent="contract", start_date="2025-01-01")
    assert len(results) >= 1
    assert any("contract_drafted" in r["action"] for r in results)