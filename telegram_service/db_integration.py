import logging
from dependencies import get_sheets, get_supervisor


# ======================================================
# Этот файл работает с DuckDB таблицами, относящимися к
# тройкам. Получает студентов, свободными группами, манипулирует таблицами
# ======================================================


logger = logging.getLogger(__name__)
store = get_supervisor()
sheets = get_sheets()


# =====================================================
# Google sheets
# =====================================================


# ===============================
# Interns
# ===============================
def _is_student_valid(student) -> bool:
    """Проверяет, валидны ли все поля студента"""
    return student["id"] and student["name"]


def import_students_from_sheets() -> bool:
    """Загружает данные из таблицы Google Sheets в локальный DuckDB таблицу students_mocks.

    Возвращает True, если все данные загружены успешно."""
    try:
        students = sheets.get_student_by_id(
            telegram_ids=[], dump_all_candidates=True  # из-за флага dump_all_candidates
        )
        if not students:
            logger.error("Нет студентов в таблице")
            return False

        for stud in students["interns"][1:]:  # берем срез из-за "шапки" колонок
            if _is_student_valid(stud):
                store.add_student(
                    student_id=stud["id"],
                    name=stud["name"],
                    mocking=stud["is_mocking"].lower() == "true",
                )
        return True
    except Exception as e:
        logger.error(f"Ошибка при загрузке данных студентов: {e}")
        return False


def export_students_to_sheets() -> bool:
    """Экспортирует данные из локального DuckDB в таблицы Google Sheets.
    Возвращает True, если все данные экспортированы успешно."""
    try:
        students = store.get_students()

        if not students:
            logger.error("Нет студентов для экспорта")

        update_payload_name = [
            {
                "id": stud["student_id"],
                "field": "name",
                "new_value": stud["name"],
            }
            for stud in students
        ]
        update_payload_mocking = [
            {
                "id": stud["student_id"],
                "field": "is_mocking",
                "new_value": "true" if stud["mocking"] else "false",
            }
            for stud in students
        ]
        update_payload = update_payload_name + update_payload_mocking
        sheets.update_student_field(update_payload)
        logger.info("Данные студентов успешно экспортированы")
    except Exception as e:
        logger.error(f"Ошибка при экспорте данных студентов: {e}")
        return False


# ===============================
# Trios
# ===============================
def import_trios_from_sheets() -> bool:
    """Загружает данные из таблиц в локальный DuckDB таблицу group и students_mocks.

    Возвращает True, если все данные загружены успешно."""
    trios = sheets.get_trios()
    if not trios:
        logger.error("Нет групп троек в таблице")
        return False

    for trio in trios:
        store.update_trio(
            trio["trio_id"],
            trio["mentor_chat_id"],
            trio["members"],
            trio["student_total_amount"],
            trio["student_max_amount"],
            trio["invite_link"],
        )
    return True


def export_trios_to_sheets() -> bool:
    """Экспортирует данные из локального DuckDB в таблицы Google Sheets.
    Возвращает True, если все данные экспортированы успешно."""
    try:
        groups = store.get_groups_ASCstudcount()
        if not groups:
            logger.error("Нет доступных групп")
            return False
        sheets.save_trios(groups)

        return True
    except Exception as e:
        logger.error(f"Ошибка при экспорте данных: {e}")
        return False


# =====================================================
# DuckDB
# =====================================================


def get_open_group_id(find_empty: bool = False) -> str | None:
    # Отсортированы по student_total_amount
    groups = store.get_groups_ASCstudcount()
    if not groups:
        logger.warning("Нет доступных групп")
        return None

    if find_empty:
        # Ищем пустую группу (student_total_amount == 0)
        for group in groups:
            if group["student_total_amount"] == 0:
                logger.info(f"Найдена пустая группа: {group}")
                return group["trio_chat_id"]
        logger.warning("Пустых групп не осталось")
        return None
    else:
        # Возвращаем первую группу (с наименьшим количеством студентов)
        open_group = groups[0]
        logger.info(f"Найденная группа с минимумом студентов: {open_group}")
        return open_group["trio_chat_id"]


def log_created_trio(chat_id: str | int, trio: list[dict]):
    store.write_event(
        0,
        "bot",
        "trio_created",
        {"chat_id": chat_id, "members": [s["student_id"] for s in trio]},
    )

    try:
        items = [
            {
                "actor": "bot",
                "user_telegram_id": chat_id,
                "action": "trio_created",
                "details": f"Создан чат {chat_id} для участников: "
                f"{', '.join(str(s['student_id']) for s in trio)}",
            }
        ]
        success = sheets.append_to_master_log(items)
        if success:
            logger.info(f"Событие записано в MasterLog: чат {chat_id}")
        else:
            logger.warning(
                f"Не удалось записать событие trio_created в MasterLog для {chat_id}"
            )
    except Exception as e:
        logger.error(f"Ошибка при записи в MasterLog: {e}")
