from pydantic import BaseModel
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Any

@dataclass
class MeetingRequest:
    student_id: int
    title: str
    start: datetime
    end: datetime
    timezone: str
    attendees: List[str]
    video: Optional[str]  # meet|null
    description: str
    event_id: str

@dataclass
class MeetingResponse:
    event_id: str
    html_link: Optional[str]
    status: str


class OrchestratorRequest(BaseModel):
    user_id: int
    chat_id: int
    role: str
    text: str
    reply_to_message_id: int | None
    file_id: str | None = None
    metadata: dict | None = None

class ReminderRequest(BaseModel):
    chat_id: int
    in_minutes: int
    text: str