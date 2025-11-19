import logging
from telegram_service.db_integration import get_open_group_id
from telegram_service.trio_database import TrioDatabase
from telegram_service.trio_telegram import TelegramService

# ===============================================
# Главный класс управления троек.
# Отвечает за high level логику управления троек
# ===============================================


logger = logging.getLogger(__name__)


class TrioManager:
    """Главный класс для управления тройками"""

    def __init__(
        self,
        db: TrioDatabase = None,
        telegram: TelegramService = None,
        trio_chat_id: int | str = None,
        mentor_chat_id: int | str = None,
        current_students: list[dict] = [],
        student_max_amount: int | str = None,
        invite_link: str = None,
    ):
        # Если не передали зависимости - создаем по умолчанию
        self.db = db or TrioDatabase()
        self.telegram = telegram or TelegramService()

        # Локальное состояние
        self.trio_chat_id = trio_chat_id
        self.mentor_chat_id = mentor_chat_id
        self.current_students = current_students
        self.student_max_amount = student_max_amount
        self.invite_link = invite_link

    # ========================================
    # СОЗДАНИЕ ТРОЕК
    # ========================================

    async def find_group_trio(self, count: int = 3) -> bool:
        """
        Создать новую тройку:
        1. Найти свободную группу
        2. Закрепить правила
        3. Выбрать студентов
        4. Отправить им ссылки
        5. Сохранить в БД
        """
        # Шаг 1: Ищем свободную группу
        chat_id = self.db.get_open_group_id(find_empty=True)
        if not chat_id:
            logger.warning("Не найдена свободная группа")
            return False

        self.student_max_amount = count
        logger.info(f"Найдена группа: {chat_id}")
        self.trio_chat_id = chat_id

        try:
            # Шаг 2: Закрепляем правила
            await self.telegram.pin_rules(chat_id)

            # Шаг 3: Получаем студентов из БД
            students = self.db.get_available_students(count=count)
            if not students:
                logger.warning("Не найдены студенты для тройки")
                return False

            self.current_students = students

            # Шаг 4: Создаем ссылку и приглашаем студентов
            invite_link = await self.telegram.create_invite_link(chat_id)
            self.invite_link = invite_link

            for student in students:
                self.telegram.send_invite_to_user(student["student_id"], invite_link)

            # Шаг 5: Сохраняем в БД
            self.db.save_trio(chat_id, students, count)

            logger.info(f"Тройка успешно создана: {chat_id}")
            return True

        except Exception as e:
            logger.exception(f"Ошибка при создании тройки: {e}")
            return False

    # ========================================
    # УПРАВЛЕНИЕ УЧАСТНИКАМИ
    # ========================================

    async def remove_student(self, student: dict) -> bool:
        """
        Удалить студента из тройки:
        1. Забанить в Telegram
        2. Удалить из БД
        3. Обновить счетчик
        """
        if not self.trio_chat_id:
            logger.error("Нет активного chat_id для удаления студента")
            return False

        try:
            # Шаг 1: Баним в Telegram
            try:
                await self.telegram.ban_user(
                    self.trio_chat_id, int(student["student_id"])
                )
            except Exception as e:
                logger.warning(
                    f"Не удалось забанить пользователя {student['student_id']}: {e}"
                )
            # Шаг 2: Удаляем из БД
            self.db.remove_student_from_trio(student)

            # Шаг 3: Обновляем локальное состояние
            if student in self.current_students:
                self.current_students.remove(student)

            # Шаг 4: Обновляем счетчик в БД
            student_names = [s["name"] for s in self.current_students]
            self.db._update_trio(
                self.trio_chat_id, len(self.current_students), student_names
            )

            logger.info(f"Студент {student['student_id']} удален")
            return True

        except Exception as e:
            logger.exception(f"Ошибка удаления студента: {e}")
            return False

    def _update_state_students(self, student_ids: list[str]):
        """Мутирует состояние, обновляя список студентов"""
        for stud_id in student_ids:
            new_student = self.db._get_student(int(stud_id))
            if new_student:  # Проверяем, что студент найден
                # Проверяем, что студент еще не в списке
                existing_student_ids = [s["student_id"] for s in self.current_students]
                if new_student["student_id"] not in existing_student_ids:
                    self.current_students.append(new_student)
        return True

    async def add_students(self, student_ids: list[str]) -> bool:
        """
        Добавить новых студентов в тройку:
        1. Создать ссылку (если еще нет)
        2. Отправить им ссылки
        """
        if not self.trio_chat_id:
            logger.error("Нет активного chat_id для добавления студентов")
            return False

        try:
            # Создаем ссылку, если еще не создана
            if not self.invite_link:
                self.invite_link = await self.telegram.create_invite_link(
                    self.trio_chat_id
                )

            # Отправляем ссылки
            for student_id in student_ids:
                self.telegram.send_invite_to_user(student_id, self.invite_link)

            self._update_state_students(student_ids)

            logger.info(
                f"Студенты добавлены. Текущие студенты: {self.current_students}"
            )
            # Обновляем связи
            self.db.save_trio(
                self.trio_chat_id, self.current_students, self.student_max_amount
            )

            logger.info(f"Приглашения отправлены: {student_ids}")
            return True

        except Exception as e:
            logger.exception(f"Ошибка добавления студентов: {e}")
            return False

    def get_mocking_students_ids(self, count=3, get_all=False):
        """Получить IDs доступных студентов для моков по количеству
        параметр count ИГНОРИРУЕТСЯ при флаге `get_all`
        """
        students = self.db.get_available_students(count, get_all)
        return [s["student_id"] for s in students]

    # ========================================
    # СЕРИАЛИЗАЦИЯ
    # ========================================

    @classmethod
    def from_dict(cls, data, db=None):
        """Создать экземпляр TrioManager из словаря"""
        if not data:
            raise ValueError("Пустой список данных")
        if len(data) > 1:
            raise ValueError("Неверный формат данных")

        data = data[0]

        # Используем переданную БД или создаем по умолчанию
        database = db or TrioDatabase()
        students = database.load_trio(data["trio_chat_id"])

        return cls(
            trio_chat_id=data["trio_chat_id"],
            current_students=students,
            invite_link=data.get("current_invite_link", None),
            db=database,  # Передаем БД для консистентности
        )
