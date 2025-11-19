from .google import GoogleCalendarProvider
from .ics import ICSCalendarProvider
from reqs import MeetingRequest
import datetime
from datetime import datetime
import logging
import time
import asyncio
from googleapiclient.errors import HttpError
from dependencies import get_sheets

sheets_adapter = get_sheets()

logger = logging.getLogger(__name__)

def get_calendar_provider():
    try:
        return GoogleCalendarProvider()
    except Exception as e:
        sheets_adapter.append_to_master_log([{
            'ts': datetime.now().replace(microsecond=0).isoformat(),
            'actor':'calendar',
            'user_telegram_id':0,
            'action':'google_provider_failed',
            'details': f'Google provider failed: {e}',
        }])
    return ICSCalendarProvider()

provider = get_calendar_provider()

async def _execute_with_retries(action_name: str, func, *args, **kwargs):
    provider_name = type(provider).__name__
    retries = 0
    max_retries = 3
    start_time = time.time()

    while retries < max_retries:
        try:
            resp = await func(*args, **kwargs)
            status = resp.status
            break
        except HttpError as e:
            if e.resp.status in (429, 500, 502, 503, 504):
                retries += 1
                status = 'failed'
                logger.warning(
                    'Transient error %s meeting with %s: %s. Retry %d/%d',
                    action_name, provider_name, e, retries, max_retries
                )
                if retries == max_retries:
                    sheets_adapter.append_to_master_log([{
                        'ts': datetime.now().replace(microsecond=0).isoformat(),
                        'actor':'calendar',
                        'user_telegram_id':0,
                        'action':'meeting_failed',
                        'details': f'Meeting {action_name} failed after {max_retries} retries ({provider_name})',
                    }])
                    raise
                await asyncio.sleep(2 ** retries)
            else:
                raise
        except Exception as e:
            retries += 1
            status = 'failed'
            logger.exception('Error %s meeting with %s', action_name, provider_name)
            if retries == max_retries:
                raise
            await asyncio.sleep(1)

    latency_ms = int((time.time() - start_time) * 1000)
    logger.info(
        'Meeting %s | provider=%s | latency_ms=%d | status=%s | retries=%d',
        action_name,
        provider_name,
        latency_ms,
        status,
        retries,
    )
    return resp

async def schedule_meeting(req: MeetingRequest, student_id: int):
    return await _execute_with_retries('scheduled', provider.schedule, req)

async def update_meeting(req: MeetingRequest):
    return await _execute_with_retries('updated', provider.update, req)

async def cancel_meeting(event_id: str):
    return await _execute_with_retries('cancelled', provider.cancel, event_id)