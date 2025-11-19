import logging
import smtplib
import uuid
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from typing import List
from icalendar import Calendar, Event, vCalAddress, vText

from settings import settings
from dependencies import get_sheets
from .base import CalendarProvider
from reqs import MeetingRequest, MeetingResponse

sheets_adapter = get_sheets()

logger = logging.getLogger(__name__)

class ICSCalendarProvider(CalendarProvider):
    def __init__(self):
        self.smtp_user = settings.BOT_EMAIL
        self.mail_from = settings.BOT_EMAIL
        self.smtp_host = 'smtp.gmail.com'
        self.smtp_port = 587
        self.smtp_pass = settings.SMTP_PASS

    def _make_ics(self, req: MeetingRequest, method: str = 'REQUEST', sequence: int = 0) -> bytes:
        cal = Calendar()
        cal.add('prodid', '//AI Assistant//company.com//')
        cal.add('version', '2.0')
        cal.add('method', method)

        event = Event()
        uid = req.event_id or str(uuid.uuid4())

        event.add('uid', uid)
        event.add('sequence', sequence)
        event.add('summary', req.title)
        event.add('dtstart', req.start)
        event.add('dtend', req.end)
        if req.description:
            event.add('description', req.description)

        organizer = vCalAddress(f'MAILTO:{self.mail_from}')
        organizer.params['cn'] = vText('AI Assistant')
        event['organizer'] = organizer

        for a in req.attendees:
            attendee = vCalAddress(f'MAILTO:{a}')
            attendee.params['role'] = vText('REQ-PARTICIPANT')
            attendee.params['partstat'] = vText('NEEDS-ACTION')
            attendee.params['rsvp'] = vText('TRUE')
            event.add('attendee', attendee, encode=0)

        cal.add_component(event)
        return cal.to_ical()  

    def _send_email(self, to: List[str], subject: str, ics_content: bytes, method: str, filename: str):
        msg = MIMEMultipart('mixed')
        msg['From'] = self.mail_from
        msg['To'] = ", ".join(to)
        msg['Subject'] = subject

        alt = MIMEMultipart('alternative')
        alt.attach(MIMEText('Please see the attached meeting invitation.', 'plain'))
        msg.attach(alt)

        ics_part = MIMEApplication(ics_content, _subtype=f'ics;method={method}')
        ics_part.add_header('Content-Disposition', f'attachment; filename="{filename}"')
        msg.attach(ics_part)

        with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
            server.starttls()
            server.login(self.smtp_user, self.smtp_pass)
            server.sendmail(self.mail_from, to, msg.as_string())

    async def schedule(self, req: MeetingRequest) -> MeetingResponse:
        ics_content = self._make_ics(req, method='REQUEST', sequence=0)
        filename = f"{req.event_id or uuid.uuid4()}.ics"

        logger.info("Sending ICS invite to %s", req.attendees)
        self._send_email(req.attendees, req.title, ics_content, 'REQUEST', filename)

        status = 'created' if sheets_adapter.add_meeting_info(req) else 'duplicate'

        return MeetingResponse(
            event_id=req.event_id,
            html_link=None,
            status=status,
        )