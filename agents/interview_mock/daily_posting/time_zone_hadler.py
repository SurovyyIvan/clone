from datetime import datetime, timedelta
import pytz
from .base import StudentDailyModel

# ==========
# Handle with different students timezones
# ==========


class TimeZoneHandler:
    def __init__(self, start_meet_hour: int = 9, end_meet_hour: int = 21):
        self.participant_timezones: dict[str, str] = {}

        self.START_MEET_HOUR = start_meet_hour
        self.END_MEET_HOUR = end_meet_hour

        self.common_time_slots = None

    def add_participant_timezones(self, participants: list[StudentDailyModel]):
        """Add a participant timezones to the handler"""
        for student in participants:
            timezone = student.timezone
            student_id = student.student_id
            if timezone in pytz.all_timezones:
                self.participant_timezones[student_id] = timezone
            else:
                raise ValueError(f"Invalid timezone: {timezone}")

    # ========== convert_to_UTCs ==========
    def _get_utc_timestamp(self, timezone: str, timestamp: float = None) -> float:
        """Return a timezone-aware local datetime (in the participant's timezone)"""
        if timestamp is None:
            local_dt = datetime.now(timezone)
        else:
            # fromtimestamp supports tz argument and returns an aware datetime
            local_dt = datetime.fromtimestamp(timestamp, timezone)

        # normalize to whole minute to avoid 7:59 vs 8:00 rounding artifacts
        local_dt = local_dt.replace(second=0, microsecond=0)
        return local_dt

    def convert_to_UTC(self, participant_id: str, timestamp: float = None) -> datetime:
        """Convert a timestamp to UTC time (returns an aware UTC datetime)"""
        timezone_str = self.participant_timezones.get(participant_id)
        if not timezone_str:
            raise ValueError(f"Timezone not set for participant {participant_id}")

        try:
            timezone = pytz.timezone(timezone_str)
            local_dt = self._get_utc_timestamp(timezone, timestamp)
            return local_dt.astimezone(pytz.utc)
        except pytz.exceptions.UnknownTimeZoneError:
            raise ValueError(f"Invalid timezone: {timezone_str}")

    def _get_local_now(self, timezone: str) -> datetime:
        tz = pytz.timezone(timezone)
        return datetime.now(tz).replace(second=0, microsecond=0)

    def get_student_time_zones(self):
        return [timezone for _, timezone in self.participant_timezones.items()]

    # ========= find_common_time_slots ==========
    def _create_participant_intervals(
        self,
    ) -> dict[str, tuple[datetime, datetime]]:
        """Create a dictionary of participant IDs and their time intervals"""
        now_utc = datetime.now(pytz.utc)
        intervals = {}

        for student_id, tz_str in self.participant_timezones.items():
            tz = pytz.timezone(tz_str)
            now_local = now_utc.astimezone(tz)

            start_local = now_local.replace(
                hour=self.START_MEET_HOUR, minute=0, second=0, microsecond=0
            )
            end_local = now_local.replace(
                hour=self.END_MEET_HOUR, minute=0, second=0, microsecond=0
            )

            # Convert borders to UTC
            intervals[student_id] = (
                start_local.astimezone(pytz.utc),
                end_local.astimezone(pytz.utc),
            )

        return intervals

    def _convert_to_UTCs(self, participant_ids: list[str]) -> list[datetime]:
        """Convert a list of participant IDs to UTC timestamps"""
        return [
            self.convert_to_UTC(participant_id) for participant_id in participant_ids
        ]

    def _find_common_time_intervals(
        self, participants: list[str]
    ) -> tuple[datetime, datetime]:
        """Find the common time interval between two time periods

        Returns:
            tuple[: Begin and end time of interval
        """
        intervals = self._create_participant_intervals()

        starts = [intervals[p][0] for p in participants]
        ends = [intervals[p][1] for p in participants]

        # 6:00 - 21:00
        # 9:00 - 24:00
        # -> 9:00 - 21: 00
        begin_time = max(starts)
        end_time = min(ends)

        if begin_time >= end_time:
            raise ValueError("No common time interval available")

        return begin_time, end_time

    def _slice_interval_time_slots(
        self, begin_time: datetime, end_time: datetime, duration: timedelta
    ) -> list[tuple[datetime, datetime]]:
        """Slice time slots into time slots by duration. UTC

        Returns:
            list[tuple[: List of time slots (begin, end, timezone)
        """
        time_slots = []
        while begin_time + duration <= end_time:
            interview_end_time = begin_time + duration
            time_slots.append((begin_time, interview_end_time))

            begin_time = interview_end_time
        return time_slots

    def find_common_time_slots(
        self, participants: list[str], time_duration: timedelta
    ) -> list[datetime]:
        """Find common time slots for students. Return slots in UTC"""
        begin_time, end_time = self._find_common_time_intervals(participants)

        begin_interview_time = begin_time
        if begin_interview_time.hour < self.START_MEET_HOUR:
            raise ValueError("Begin time is before setted start time")

        end_interview_time = end_time
        if end_interview_time.hour > self.END_MEET_HOUR:
            raise ValueError("End time is after setted end time")

        sliced_common_time_slots = self._slice_interval_time_slots(
            begin_interview_time, end_interview_time, time_duration
        )
        self.common_time_slots = sliced_common_time_slots
        return sliced_common_time_slots

    def format_time_slots_to_message(
        self, common_time_slots: list[tuple[datetime, datetime]] = None
    ):
        if common_time_slots is None:
            common_time_slots = self.common_time_slots

        message = ""

        for startime_slot, endtime_slot in common_time_slots:
            message += f"=== SLOT {startime_slot.strftime('%Y-%m-%d %H:%M')} - {endtime_slot.strftime('%H:%M')} UTC ===\n"

            for student_id, tz_str in self.participant_timezones.items():
                tz = pytz.timezone(tz_str)
                local_start = startime_slot.astimezone(tz)
                local_end = endtime_slot.astimezone(tz)
                message += f"{tz_str}: {local_start.strftime('%H:%M')} - {local_end.strftime('%H:%M')}\n"
            message += "\n"

        return message
