from datetime import datetime, timedelta
import random
from agents.interview_mock.daily_posting.scenario import DailyScenario
from .base import StudentDailyModel, InterviewRole
from .time_zone_hadler import TimeZoneHandler
from llm.providers.openai_client import llm

# =================
# Daily scenarios generation for interview
# Automaticly handle timezones
# =================


class DailyPostsManager:
    """Manages daily rotation roles and scenarios"""

    def __init__(
        self,
        student_amount=3,
        interview_duration=timedelta(hours=1),
        amount_of_live_code_interview: int = 1,
    ):
        self.STUDENTS_COUNT = student_amount
        self.amount_of_live_code_interview = amount_of_live_code_interview
        self.student_list = []
        self._role_rotation_index = 0

        self.timezone_handler = TimeZoneHandler()
        self.interview_duration = interview_duration

        self.daily_scenarios: dict[str, DailyScenario] = {}

    # =========== API ===========
    def form_avaible_times_message(self):
        """
        Generate human-readable text listing available interview time slots.

        Finds common free time across all registered students and formats
        it as a message showing each student's local timezone.

        Returns:
            Formatted string like:
            "Alice: 14:00–15:00 (UTC+3); Bob: 11:00–12:00 (EST); ..."

        Raises:
            ValueError: If no students registered or no common slots found

        Note:
            Internally calls get_available_time_slots() but doesn't cache results
        """

        self.get_avaible_time_slots()
        message = self._format_time_periods()

        return message

    def generate_message_for_scenarios(self, scenario_id: str):
        return self.daily_scenarios[scenario_id].generate_message()

    def create_daily_scenarios(self, count: int = 3):
        """
        Generate interview scenarios with automatic role rotation.

        Creates {count} scenarios using available time slots from student
        calendars. Automatically assigns rotating roles (Interviewer,
        Candidate, Observer) and randomly selects which scenarios include
        live coding challenges.

        Args:
            count: Number of scenarios to generate (default: 3)

        Returns:
            Dictionary mapping scenario IDs to DailyScenario objects.
            Keys are UTC timestamps in format "YYYYMMDD_HHMM".

        Raises:
            ValueError: If fewer than {STUDENTS_COUNT} students registered
            ValueError: If no common time slots available

        Example:
            >>> manager.add_student(alice)
            >>> manager.add_student(bob)
            >>> manager.add_student(carol)
            >>> scenarios = manager.create_daily_scenarios(count=2)
            >>> list(scenarios.keys())
            ['20250424_1400', '20250424_1600']
        """
        if len(self.student_list) < self.STUDENTS_COUNT:
            raise ValueError("Not enough students to generate daily scenario")

        scnarios_with_live_code_indx = self._get_indexes_livecode_scenario(count)
        avaible_slots = self.get_avaible_time_slots()
        if not avaible_slots:
            raise ValueError("No common available time slots found")

        for i, slot in enumerate(avaible_slots[:count]):
            # New scenario - new roles
            student_roles = self._form_interview_roles()

            scenario_id = slot[0].strftime("%Y%m%d_%H%M")
            scenario = DailyScenario(
                students=self.student_list,
                interview_start_time_utc=slot[0],
                interview_end_time_utc=slot[1],
                id_utc=scenario_id,
                have_live_code=(i in scnarios_with_live_code_indx),
            )

            self.daily_scenarios[scenario_id] = scenario  # save by ID (in UTC)

        return self.daily_scenarios

    # ======== work with scenarios ========
    def update_scenario_date(self, scenario_id: str, time_start: datetime):
        """Reschedule scenario"""
        scenario = self.daily_scenarios.get(scenario_id)
        if scenario:
            time_end = time_start + self.interview_duration
            scenario.set_new_date(time_start, time_end)

    def update_scenario_theme(self, scenario_id: str, prompt: str = ""):
        """
        Regenerate interview theme using LLM.

        Args:
            scenario_id: Target scenario identifier
            prompt: Optional user guidance for theme generation.
                    If empty, generates generic ML/AI interview theme.

        Example:
            >>> manager.update_scenario_theme(
            ...     "20250424_1400",
            ...     prompt="Focus on computer vision"
            ... )
            # Theme changes to something like "Real-time object detection pipeline"

        Note:
            Makes external LLM API call - may take 1-3 seconds
        """
        scenario = self.daily_scenarios.get(scenario_id)
        if scenario:
            scenario.generate_theme(prompt)

    def create_scenario_invites(self, scenario_id: str):
        """Create meet invite for scenario"""
        scenario = self.daily_scenarios.get(scenario_id)
        if scenario:
            return scenario.create_meet_invite()
        raise ValueError("No such scenario")

    def add_student(self, student: StudentDailyModel):
        """Add student to the student roration"""
        students_len = len(self.student_list)
        if students_len == self.STUDENTS_COUNT:
            raise ValueError(f"Maximum {self.STUDENTS_COUNT} students allowed")

        student.manager_list_index = students_len - 1
        self.student_list.append(student)

    # ====== getters ======
    def get_scenario_ids(self):
        """Get daily scenario IDs"""
        return list(self.daily_scenarios.keys())

    def get_scenario(self, scenario_id: str) -> DailyScenario:
        """
        Retrieve a scheduled interview scenario.

        Args:
            scenario_id: UTC-based identifier (format: YYYYMMDD_HHMM)

        Returns:
            DailyScenario if found, None otherwise

        Example:
            >>> manager.get_scenario("20250423_1400")
            <DailyScenario: ML System Design @ 14:00 UTC>
        """
        return self.daily_scenarios.get(scenario_id)

    def list_scenarios(self) -> list[DailyScenario]:
        """Return all stored scenarios"""
        return list(self.daily_scenarios.values())

    def get_student_roles(self) -> list[(str, InterviewRole)]:
        return [(student.name, student.role.value) for student in self.student_list]

    # ====== removers =======
    def remove_student(self, student_id: int):
        """Delete student"""
        self.student_list.pop(student_id, None)

    # ======= timezones ========
    def _setup_timezone_manager(self):
        self.timezone_handler.add_participant_timezones(self.student_list)

    def get_avaible_time_slots(self) -> list[datetime]:
        """Check students timezones and return available time slots"""
        self._setup_timezone_manager()

        student_ids = [student.student_id for student in self.student_list]
        slots = self.timezone_handler.find_common_time_slots(
            participants=student_ids, time_duration=self.interview_duration
        )

        return slots

    # ========= private ==========
    def _form_interview_roles(self):
        """Assingn and return new interview roles"""
        self._assing_interview_roles()
        get_student_roles = self.get_student_roles()

        return get_student_roles

    def _assing_role(self, student_index: int, role: InterviewRole):
        self.student_list[student_index].role = role

    def _assing_interview_roles(self):
        """Assign unique roles for interview rotation"""
        for role in InterviewRole:
            # For cycle logic
            studet_indx = self._role_rotation_index % self.STUDENTS_COUNT
            self._assing_role(studet_indx, role)
            self._role_rotation_index += 1

        # add offset to the roles loop
        # [I, C, O] offset +1
        # [O, I, C] offset +1
        # [C, O, I] offset +1
        self._role_rotation_index += 1

    def _format_time_periods(self):
        return self.timezone_handler.format_time_slots_to_message()

    def _get_indexes_livecode_scenario(self, count) -> set[int]:
        """Return indexes of scenarios with livecoding choosed randomly"""
        live_code_indices = set(
            random.sample(
                range(count),
                k=self.amount_of_live_code_interview,
            )
        )
        return live_code_indices
