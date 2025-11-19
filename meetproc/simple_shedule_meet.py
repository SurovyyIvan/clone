import asyncio
from datetime import datetime
import logging
import pytz
from adapters.calendar.base import MeetingRequest, MeetingResponse
from adapters.calendar import schedule_meeting
from settings import settings
import concurrent.futures

# =================
# simple API for meets
# =================

logger = logging.getLogger(__name__)

# Sevice to generate trancsripts and video
FIREFLIES_EMAIL = settings.FIREFLIES_EMAIL


def sync_create_meet_invite(
    meet_organizer_id: int,
    atendee_emails: list[str],
    title: str,
    start_time: datetime,
    end_time: datetime,
    description: str = "",
    add_fireflies: bool = False,
) -> MeetingResponse:
    """Synchronously run meet creation in a separate thread with new event loop.

    Use UTC timezones

    Args:
        meet_organizer_id (int): student id to bound meet in table
        atendee_emails (list[str]): listof atendees emails
        title (str): title of meet
        start_time (datetime): start time of meet. In UTC
        end_time (datetime): end time of meet. In UTC
        description (str, optional): Description of invite email. Defaults to "".
        add_fireflies (bool, optional): Add fireflies to meet. Defaults to False.

    Returns:
        MeetingResponse: Meeting response object
    """

    def run_in_thread():

        new_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(new_loop)
        try:
            result = new_loop.run_until_complete(
                async_create_meet_invite(
                    meet_organizer_id,
                    atendee_emails,
                    title,
                    start_time,
                    end_time,
                    description,
                    add_fireflies,
                )
            )
            logger.info(f"Inside thread - result: {result}")
            return result
        finally:
            new_loop.close()

    # Starting in new thread
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(run_in_thread)
        result = future.result()
        return result


async def async_create_meet_invite(
    meet_organizer_id: int,
    atendee_emails: list[str],
    title: str,
    start_time: datetime,
    end_time: datetime,
    description: str = "",
    add_fireflies: bool = False,
) -> MeetingResponse:
    """Asycnronyosly run meet creation.
    Use UTC timezones

    Args:
        meet_organizer_id (int): student id to bound meet in table
        atendee_emails (list[str]): listof atendees emails
        title (str): title of meet
        start_time (datetime): start time of meet. In UTC
        end_time (datetime): end time of meet. In UTC
        description (str, optional): Description of invite email. Defaults to "".
        add_fireflies (bool, optional): Add fireflies to meet. Defaults to False.

    Returns:
        MeetingResponse: Meeting response object
    """
    meet_organizer_id = meet_organizer_id
    logger.info(f"Meet bounded to: {meet_organizer_id}")

    if add_fireflies:
        atendee_emails.append(FIREFLIES_EMAIL)
        logger.info("Added fireflies to meet")

    logger.info(f"Before schedule_meeting call")
    response = await schedule_meeting(
        MeetingRequest(
            student_id=meet_organizer_id,
            event_id=0,
            title=title,
            description=description,
            start=start_time.replace(tzinfo=pytz.timezone("UTC")),
            end=end_time.replace(tzinfo=pytz.timezone("UTC")),
            timezone="UTC",
            attendees=atendee_emails,
            video="meet",
        ),
        student_id=meet_organizer_id,
    )
    logger.info(
        f"After schedule_meeting, response type: {type(response)}, value: {response}"
    )
    logger.info(f"Meet invite created for {atendee_emails}")
    return response
