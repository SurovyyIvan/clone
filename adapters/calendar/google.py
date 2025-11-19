import logging
import tempfile
from settings import settings
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from settings import settings
from reqs import MeetingRequest, MeetingResponse
from dependencies import get_sheets
from .base import CalendarProvider

logger = logging.getLogger(__name__)
sheets_adapter = get_sheets()

SCOPES = ['https://www.googleapis.com/auth/calendar']

client_id_json = settings.CLIENT_ID_JSON
token_json = settings.TOKEN_JSON

class GoogleCalendarProvider(CalendarProvider):
    def __init__(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as temp_file:
                temp_file.write(token_json)
                temp_file_path = temp_file.name
        creds = Credentials.from_authorized_user_file(temp_file_path, SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:

                with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as temp_file:
                    temp_file.write(client_id_json)
                    temp_file_path = temp_file.name

                flow = InstalledAppFlow.from_client_secrets_file(
                    temp_file_path, SCOPES
                )

                creds = flow.run_local_server(port=0)

        self.service = build('calendar', 'v3', credentials=creds)

    def _make_event_body(self, req: MeetingRequest) -> dict:
        body = {
            'summary': req.title,
            'description': req.description,
            'start': {
                'dateTime': req.start.isoformat(),
                'timeZone': req.timezone,
            },

            'end': {
                'dateTime': req.end.isoformat(),
                'timeZone': req.timezone,
            },
            'attendees': [{'email': a} for a in req.attendees],
            'extendedProperties': {
                'private': {'event_id': req.event_id}
            },
        }

        if req.video:
            body['conferenceData'] = {
                'createRequest': {
                    'requestId': f"{req.event_id}-conf",
                    'conferenceSolutionKey': {'type': 'hangoutsMeet'},
                }
            }

        return body

    async def schedule(self, req: MeetingRequest) -> MeetingResponse:
        body = self._make_event_body(req)

        logger.info('Creating Google Calendar event: %s', body['summary'])
        event = (
            self.service.events()
            .insert(
                calendarId='primary',
                body=body,
                conferenceDataVersion=1,
                sendUpdates='all',
            )
            .execute()
        )
        req.event_id = event['id']


        status = 'created' if sheets_adapter.add_meeting_info(req) else 'duplicate'

        return MeetingResponse(
            event_id=event['id'],
            html_link=event.get('htmlLink'),
            status=status,
        )

    async def update(self, req: MeetingRequest) -> MeetingResponse:
        if not sheets_adapter.update_meeting_info(req):
            return MeetingResponse(
                event_id=req.event_id,
                html_link=None,
                status='not found',
            )

        body = self._make_event_body(req)

        logger.info('Updating Google Calendar event %s', req.event_id)
        event = (
            self.service.events()
            .update(
                calendarId='primary',
                eventId=req.event_id,
                body=body,
                conferenceDataVersion=1,
                sendUpdates='all',
            )
            .execute()
        )

        return MeetingResponse(
            event_id=req.event_id,
            html_link=event.get('htmlLink'),
            status='updated',
        )

    async def cancel(self, event_id: str) -> MeetingResponse:
        logger.info('Cancelling Google Calendar event %s', event_id)
        self.service.events().delete(
            calendarId='primary',
            eventId=event_id,
            sendUpdates='all',
        ).execute()

        return MeetingResponse(
            event_id=event_id,
            html_link=None,
            status='cancelled',
        )