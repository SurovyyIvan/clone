import hashlib
import json
from typing import Any, Dict, Optional
import duckdb
from jinja2 import Environment, select_autoescape
import os
import sys
from pathlib import Path

if sys.platform == "win32":
    # Папка проекта (например D:\ai-assistant\AI_Assistant_Bot)
    project_root = Path(__file__).resolve().parent.parent
    gtk_root = project_root / "agents" / "GTK3"

    # добавляем и /bin, и /lib — некоторые dll там
    dll_dirs = [
        gtk_root / "bin",
        gtk_root / "lib"
    ]

    for path in dll_dirs:
        if path.is_dir():
            try:
                os.add_dll_directory(str(path))
                print(f"[WeasyPrint Fix] Added DLL directory: {path}")
            except Exception as e:
                print(f"[WeasyPrint Fix] Failed to add {path}: {e}")
        else:
            print(f"[WeasyPrint Fix] WARNING: Missing path {path}")
else:
    print("[WeasyPrint Fix] Non-Windows system detected — skipping DLL setup.")

from weasyprint import HTML
from settings import settings
from dependencies import get_sheets
from adapters.driveAdapter import DriveAdapter


def _get_template_from_drive(template_id: str) -> str:
    """
    Загружает шаблон HTML из Google Drive по file_id.

    Args:
        template_id (str): ID файла шаблона в Google Drive

    Returns:
        str: Содержимое HTML шаблона

    Raises:
        RuntimeError: Если не удалось загрузить шаблон
    """
    try:
        drive = DriveAdapter()
        drive.authenticate_drive()

        file_bytes = drive.download_file_from_drive(template_id)

        try:
            content = file_bytes.decode('utf-8')
        except UnicodeDecodeError:

            try:
                content = file_bytes.decode('cp1251')
            except UnicodeDecodeError:
                content = file_bytes.decode('latin1')

        return content

    except (ValueError, RuntimeError, FileNotFoundError, ConnectionError) as e:
        raise RuntimeError(
            f"Не удалось загрузить шаблон из Google Drive: {str(e)}") from e
    except Exception as e:
        raise RuntimeError(
            f"Ошибка при загрузке шаблона из Google Drive: {str(e)}") from e


def _render_template_from_drive(template_id: str, **context) -> str:
    """
    Рендерит шаблон из Google Drive с переданными данными.

    Args:
        template_id (str): ID файла шаблона в Google Drive
        **context: Переменные для подстановки в шаблон

    Returns:
        str: Отрендеренный HTML

    Raises:
        RuntimeError: Если не удалось загрузить или отрендерить шаблон
    """
    try:
        template_content = _get_template_from_drive(template_id)
        temp_env = Environment(autoescape=select_autoescape(["html", "xml"]))
        template = temp_env.from_string(template_content)
        return template.render(**context)
    except Exception as e:
        raise RuntimeError(
            f"Ошибка при рендеринге шаблона из Google Drive: {str(e)}") from e


def _hash_key(collected_fields: Dict[str, Any], offer_params: Dict[str, Any], contract_type: str = "dpa") -> str:
    payload = {
        "collected_fields": collected_fields,
        "offer_params": offer_params,
        "contract_type": contract_type
    }

    canonical = json.dumps(payload, ensure_ascii=False,
                           sort_keys=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _ensure_duckdb():
    """Создает таблицу contracts если не существует"""
    with duckdb.connect(settings.CONTRACTS_DUCKDB_PATH) as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS contracts (
                hash_key TEXT PRIMARY KEY,
                pdf_url TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT now()
            )
            """
        )


def _lookup_existing(con, hash_key: str) -> Optional[str]:
    try:
        res = con.execute("SELECT pdf_url FROM contracts WHERE hash_key = ?", [
                          hash_key]).fetchone()
        return res[0] if res else None
    except Exception:
        return None


def _save_record(con, hash_key: str, pdf_url: str) -> None:
    con.execute("INSERT OR REPLACE INTO contracts(hash_key, pdf_url) VALUES (?, ?)", [
                hash_key, pdf_url])


def render_pdf(collected_fields: Dict[str, Any], offer_params: Dict[str, Any]) -> dict:
    """
    Генерирует Data Processing Agreement (PDF) и Service Agreement (PDF).

    Возвращает dict:
        'pdf_url_dpa': <...>, # основной шаблон offer.html
        'pdf_url_service': <...> # Service Agreement шаблон
    """
    try:
        hash_key = _hash_key(
            collected_fields, offer_params, contract_type="dpa")
        _ensure_duckdb()

        with duckdb.connect(settings.CONTRACTS_DUCKDB_PATH) as con:
            existing = _lookup_existing(con, hash_key)

            if existing:
                if existing.startswith("file://"):
                    import os
                    file_path = existing.replace("file://", "")
                    if os.path.exists(file_path):
                        pdf_url_dpa = existing
                    else:
                        con.execute(
                            "DELETE FROM contracts WHERE hash_key = ?", [hash_key])
                        pdf_url_dpa = None
                else:
                    pdf_url_dpa = existing
            else:
                pdf_url_dpa = None

            if not pdf_url_dpa:
                from datetime import datetime

                if hasattr(settings, 'GOOGLE_DRIVE_OFFER_TEMPLATE_ID') and settings.GOOGLE_DRIVE_OFFER_TEMPLATE_ID:
                    try:
                        html_str = _render_template_from_drive(
                            settings.GOOGLE_DRIVE_OFFER_TEMPLATE_ID,
                            collected=collected_fields,
                            offer=offer_params,
                            now=datetime.now
                        )
                    except Exception as e:
                        raise RuntimeError(
                            f"Не удалось загрузить шаблон из Google Drive: {e}")
                else:
                    raise RuntimeError("Google Drive шаблоны не настроены")

                pdf_bytes = HTML(string=html_str, base_url=".").write_pdf()

                if hasattr(settings, 'DRIVE_CONTRACTS_FOLDER_ID') and settings.DRIVE_CONTRACTS_FOLDER_ID:
                    try:
                        drive = DriveAdapter()
                        drive.authenticate_drive()

                        filename = f"contract_{hash_key[:8]}.pdf"
                        folder_id = settings.DRIVE_CONTRACTS_FOLDER_ID

                        result = drive.upload_file_to_drive(
                            pdf_bytes=pdf_bytes, filename=filename, folder_id=folder_id, make_public=True)

                        if not result.get("success"):
                            raise RuntimeError(
                                f"Drive upload failed: {result.get('error')}")

                        pdf_url = result.get("view_url")
                        if not pdf_url:
                            raise RuntimeError(
                                "No view_url returned from Drive upload")

                        pdf_url_dpa = pdf_url

                    except Exception as e:
                        import os
                        local_path = f"contracts_{hash_key[:8]}.pdf"
                        with open(local_path, "wb") as f:
                            f.write(pdf_bytes)
                        pdf_url_dpa = f"file://{os.path.abspath(local_path)}"
                else:
                    import os
                    local_path = f"contracts_{hash_key[:8]}.pdf"
                    with open(local_path, "wb") as f:
                        f.write(pdf_bytes)
                    pdf_url_dpa = f"file://{os.path.abspath(local_path)}"

                _save_record(con, hash_key, pdf_url_dpa)

        service_fields = collected_fields.copy()
        service_fields.update({
            "role": service_fields.get("role", "Machine Learning Engineer"),
            "work_hours": service_fields.get("work_hours", "40 hours per week"),
            "trial_period_duration": service_fields.get("trial_period_duration", "3 months"),
            "trial_period_months": "one (1) month",
            "payment_days": "thirty (30) days",
            "termination_notice_days": "14 days",
            "cure_period_days": "three (3) days",
            "non_compete_period": "one (1) year",
            "non_solicitation_period": "twelve (12) months",
            "governing_law": "Georgia",
            "jurisdiction_city": "Tbilisi, Georgia",
            "company_representative_name": "EVIDANTIX Representative",
            "company_representative_title": "HR Manager"
        })

        service_params = offer_params.copy()
        service_params["rate"] = service_fields["work_hours"]

        service_hash_key = _hash_key(
            service_fields, service_params, contract_type="service_agreement")

        with duckdb.connect(settings.CONTRACTS_DUCKDB_PATH) as con:
            existing_service = _lookup_existing(con, service_hash_key)

            if existing_service:
                if existing_service.startswith("file://"):
                    import os
                    file_path = existing_service.replace("file://", "")
                    if os.path.exists(file_path):
                        pdf_url_service = existing_service
                    else:
                        con.execute("DELETE FROM contracts WHERE hash_key = ?", [
                                    service_hash_key])
                        pdf_url_service = None
                else:
                    pdf_url_service = existing_service
            else:
                pdf_url_service = None

            if not pdf_url_service:
                html_str_service = _render_template_from_drive(
                    settings.GOOGLE_DRIVE_SERVICE_AGREEMENT_TEMPLATE_ID,
                    collected=service_fields,
                    offer=service_params,
                    now=datetime.now
                )

                pdf_bytes_service = HTML(
                    string=html_str_service, base_url=".").write_pdf()

                if hasattr(settings, 'DRIVE_CONTRACTS_FOLDER_ID') and settings.DRIVE_CONTRACTS_FOLDER_ID:
                    try:
                        if 'drive' not in locals():
                            drive = DriveAdapter()
                            drive.authenticate_drive()

                        filename_service = f"service_agreement_{service_hash_key[:8]}.pdf"
                        result_service = drive.upload_file_to_drive(
                            pdf_bytes=pdf_bytes_service,
                            filename=filename_service,
                            folder_id=settings.DRIVE_CONTRACTS_FOLDER_ID,
                            make_public=True
                        )

                        if result_service.get("success"):
                            pdf_url_service = result_service.get("view_url")
                        else:
                            raise RuntimeError(
                                f"Service Agreement Drive upload failed: {result_service.get('error')}")

                    except Exception as e:
                        import os
                        local_path_service = f"service_agreement_{service_hash_key[:8]}.pdf"
                        with open(local_path_service, "wb") as f:
                            f.write(pdf_bytes_service)
                        pdf_url_service = f"file://{os.path.abspath(local_path_service)}"
                else:
                    import os
                    local_path_service = f"service_agreement_{service_hash_key[:8]}.pdf"
                    with open(local_path_service, "wb") as f:
                        f.write(pdf_bytes_service)
                    pdf_url_service = f"file://{os.path.abspath(local_path_service)}"

                _save_record(con, service_hash_key, pdf_url_service)

        return {
            "pdf_url_dpa": pdf_url_dpa,
            "pdf_url_service": pdf_url_service
        }

    except Exception as e:
        raise RuntimeError(f"PDF generation failed: {str(e)}") from e
