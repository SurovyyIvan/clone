from enum import Enum
from pydantic import BaseModel

# ===========
# Define states of daily scenario posts
# ===========


class StudentDailyModel(BaseModel):
    name: str
    role: str = None
    email: str
    student_id: str = None
    timezone: str

    manager_list_index: int = None


class InterviewRole(Enum):
    __order__ = "INTERVIEWER CANDIDATE OBSERVER"  # For iteration
    INTERVIEWER = "interviewer"
    CANDIDATE = "candidate"
    OBSERVER = "observer"
