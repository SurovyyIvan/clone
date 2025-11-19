import asyncio
import logging
from datetime import datetime
import pytz
import copy
from agents.interview_mock.daily_posting.base import InterviewRole, StudentDailyModel
from meetproc.simple_shedule_meet import sync_create_meet_invite
from llm.providers.openai_client import llm
from settings import settings

# ===================
# DailyScenario object ( Entity of interview scenario)
# Contains theme, students emails, interview roles, start and end times
# Configurable
# ===================

MODEL_PROMT_THEME = (
    "Твоя роль — организатор технических интервью."
    "Придумай уникальную, конкретную тему интервью, которая могла бы использоваться для оценки кандидата в области: "
    "Machine Learning / Artificial Intelligence / Data Science / ML System Design. ИЛИ по желанию пользователя: %s"
    "Тема должна:"
    "Быть сформулирована в 3–7 словах."
    "Звучать естественно и профессионально, как реальная тема собеседования."
    "Каждый раз отличаться от предыдущих (вариативность приветствуется)."
    "Могут быть как практические, так и концептуальные темы."
    "Допускаются форматы вроде:"
    "Designing scalable ML inference pipeline"
    "Evaluating fairness in recommendation models"
    "Optimizing data workflows for LLMs"
    "Causal inference in healthcare datasets"
    "Reinforcement learning for real-time bidding"
    "Не добавляй пояснений, описаний или контекста."
    "Выведи только одну тему — кратко, ёмко и оригинально."
)
MODEL_PROMT_MESSAGE = (
    "Ты - умный помощник. Твоя роль - организовать интервью."
    "Стадерам разданы 3 роли: %s. Озвучиь их им"
    "Тема интеврью: %s"
    "Обязателен ли для интервью live code: %s"
    "Твое сообщение должно содержать: "
    "Тему интерьвю. Отрасль, позицию и стиль"
    "Предоставь пользователям кратую инструкцию к ознакомлению"
    "Имей в виду, что твое сообщение - часть одной большой генерации"
    "Время проведения интервью для каждого стажёра: %s."
    "Предложи поменять время из уже имеющегося заготовленного промжутка, если их не устраивает"
)

FIREFLIES_EMAIL = settings.FIREFLIES_EMAIL


class DailyScenario:
    def __init__(
        self,
        students: list[StudentDailyModel],
        interview_start_time_utc: datetime,
        interview_end_time_utc: datetime,
        id_utc: str,
        have_live_code: bool,
    ):
        self.theme = None
        # deep copy because we have list of objects
        self.students = copy.deepcopy(students)

        self.interview_start_time = interview_start_time_utc
        self.interview_end_time = interview_end_time_utc
        self.have_live_code = have_live_code

        self.id_utc = id_utc
        self.logger = logging.getLogger(self.__class__.__name__)

        self.generate_theme()

    def generate_theme(self, user_promt: str = ""):
        "Generate theme for students scenario"

        llm_response = llm.chat(
            messages=[], system=(MODEL_PROMT_THEME % (user_promt)), temperature=0.6
        )
        self.theme = llm_response.content
        return self.theme

    def set_new_date(
        self, interview_start_time_utc: datetime, interview_end_time_utc: datetime
    ):
        self.interview_start_time = interview_start_time_utc
        self.interview_end_time = interview_end_time_utc

    def create_meet_invite(self):
        "Create meet invite for students"

        self._log_students_times()

        return sync_create_meet_invite(
            self._get_meet_organizer_id(),
            [s.email for s in self.students if s.email],
            f"Mock Interview: {self.theme or "undefined theme"}",
            self.interview_start_time,
            self.interview_end_time,
            add_fireflies=True,
        )

    def generate_message(self):
        "Generate message for students scenario"
        times_text = self._format_local_times()
        interviewers = [(student.name, student.role.value) for student in self.students]

        llm_response = llm.chat(
            messages=[],
            system=(
                str(
                    MODEL_PROMT_MESSAGE  # Formatting with values
                    % (
                        " ".join(str(interviewers)),  # names with roles
                        self.theme or "undefined theme",  # theme
                        self.have_live_code,
                        times_text,  # timezones
                    ),
                )
            ),
        )
        return llm_response.content

    # ============ private ================
    def _get_students_local_times(self) -> dict[str, tuple[datetime, datetime]]:
        """
        Return dict with student's name -> (local_start, local_end)
        Converts UTC interview times to each student's local timezone.
        """
        local_times = {}
        for student in self.students:
            tz_name = getattr(student, "timezone", None)
            if not tz_name:
                continue
            try:
                tz = pytz.timezone(tz_name)
                local_start = self.interview_start_time.astimezone(tz)
                local_end = self.interview_end_time.astimezone(tz)
                local_times[student.name] = (local_start, local_end)
            except Exception as e:
                self.logger.warning(
                    f"Invalid timezone for {student.name}: {tz_name} ({e})"
                )
        return local_times

    # ==== create_meet_invite ====
    def _log_students_times(self):
        "Log student's local times"
        local_times = self._get_students_local_times()
        for email, (start, end) in local_times.items():
            self.logger.info(
                f"{email} local time: {start.strftime('%H:%M')} - {end.strftime('%H:%M')} ({start.tzinfo})"
            )

    def _get_meet_organizer_id(self) -> str:
        "Get meet organizer student ID (INTERVIEWER as organizer)"
        for student in self.students:
            # use INTERVIEWER as organizer
            if student.role == InterviewRole.INTERVIEWER:
                self.logger.info(f"Meet bounded to: {student.student_id}")
                return student.student_id

    def _format_local_times(self):
        "Return formatted text for students timezones"
        local_times = self._get_students_local_times()
        times_text = "; ".join(
            f"{name}: {s.strftime('%H:%M')}–{e.strftime('%H:%M')} ({s.tzinfo})"
            for name, (s, e) in local_times.items()
        )

        return times_text

    # ===== for serialization =====
    def to_dict(self):
        return {
            "theme": self.theme,
            "students": self.students_emails,
            "interview_roles": [r.value for r in self.interview_roles],
            "interview_start_time_utc": self.interview_start_time.isoformat(),
            "interview_end_time_utc": self.interview_end_time.isoformat(),
            "id_utc": self.id_utc,
        }

    @classmethod
    def from_dict(cls, data: dict):
        scenario = cls(
            student_emails=data["students"],
            interview_roles=[InterviewRole(r) for r in data["interview_roles"]],
            interview_start_time_utc=datetime.fromisoformat(
                data["interview_start_time_utc"]
            ),
            interview_end_time_utc=datetime.fromisoformat(
                data["interview_end_time_utc"]
            ),
            id_utc=data.get("id_utc", "undefined"),
        )
        scenario.theme = data.get("theme")
        return scenario
