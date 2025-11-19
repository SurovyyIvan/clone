import logging
import random
from dependencies import get_supervisor
from telegram_service.db_integration import (
    log_created_trio,
)

# ======================================================
# Этот файл являтся подклассом основного менеджера
# Отвечает за работу базы данных в конкретной тройке
# Этот файл является подклассом основного менеджера.
# Он отвечает за работу с базой данных конкретной тройки.
# ======================================================

logger = logging.getLogger(__name__)


class TrioDatabase:
    """Класс для работы с БД троек"""

    def __init__(self, supervisor=None):
        self.store = supervisor or get_supervisor()

    def load_trio(self, chat_id: int) -> list[dict]:
        """Загрузить тройку из БД"""
        return self.store.get_students_in_trio(chat_id)

    def get_available_students(self, count: int = 3, get_all=False) -> list[dict]:
        """Получить студентов для моков

        Args:
            count (int, optional): Количество СЛУЧАЙНО отобранных студентов. Defaults to 3.
            get_all (bool, optional): Получить список всех доступных студентов. Defaults to False.

        Returns:
            list[dict]: Список отобранных студентов, по заданному количеству
        """
        mocking_students = self.store.get_mocking_students()
        if get_all:
            return mocking_students

        if len(mocking_students) < count:
            logger.warning(
                f"Недостаточно студентов: нужно {count}, есть {len(mocking_students)}"
            )
            return []

        selected = random.sample(mocking_students, count)
        logger.info(f"Выбраны студенты: {[s['student_id'] for s in selected]}")
        return selected

    def save_trio(self, chat_id: int, students: list[dict], max_count=None):
        """Сохранить тройку в БД"""
        # Получаем только имена студентов для сохранения в БД
        students_names = [s["name"] for s in students]

        for student in students:
            student["mocking"] = False  # Студент больше не доступен для других троек
            self._update_student_info(student)
            self._link_student(student["student_id"], chat_id)

        # Логируем создание тройки
        log_created_trio(chat_id, students)
        self._update_trio(chat_id, len(students), students_names, max_count)
        logger.info(f"Тройка сохранена: chat_id={chat_id}, студентов={len(students)}")

    def remove_student_from_trio(self, student: dict):
        """Убрать студента из тройки"""
        student["mocking"] = True  # Студент снова доступен для других троек
        self._unlink_student(student["student_id"])
        self._update_student_info(student)
        logger.info(f"Студент {student['student_id']} удален из тройки в БД")

    def get_open_group_id(self, find_empty: bool = False) -> str | None:
        # Отсортированы по student_total_amount
        groups = self.store.get_groups_ASCstudcount()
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

    # ========================================
    # Функции для менеджмента бд
    # ========================================
    def _update_student_info(self, student: dict):
        """Обновляет информацию о студенте в таблице"""
        print(student)
        self.store.add_student(
            student_id=student["student_id"],
            name=student["name"],
            mocking=student["mocking"],
        )

    def _update_trio(
        self, chat_id: int, new_count: int, student_names: list[str], max_count=None
    ):
        """Обновить количество участников в тройке"""
        self.store.update_trio(
            trio_chat_id=chat_id,
            student_names=student_names,
            student_total_amount=new_count,
            max_count=max_count,
        )

    def _get_student(self, student_id: int):
        """Получить сущность студента из базы данных"""
        return self.store.get_student(student_id)

    def _link_student(self, student_id: int, trio_id: int) -> bool:
        """Связать студента с тройкой"""
        return self.store.link_student_trio(student_id, trio_id)

    def _unlink_student(self, student_id: int) -> bool:
        """Развязать студента с тройкой"""
        return self.store.unlink_student_trio(student_id)
