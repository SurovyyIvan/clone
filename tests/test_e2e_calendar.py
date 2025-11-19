import pytest
from datetime import datetime
import pytz
from reqs import MeetingRequest
from adapters.calendar import schedule_meeting, update_meeting, cancel_meeting
from adapters.calendar.ics import ICSCalendarProvider

def sample_request(start_time=datetime(2025, 9, 28, 17, 0, tzinfo=pytz.timezone("Europe/Warsaw")), 
    end_time=datetime(2025, 9, 28, 17, 30, tzinfo=pytz.timezone("Europe/Warsaw")), event_id="unit-test-123"):
    return MeetingRequest(
        student_id=123,
        title="Test Meeting",
        description="Unit test meeting",
        start=start_time,
        end=end_time,
        timezone="Europe/Warsaw",
        attendees=["valexeichik@gmail.com"],
        event_id=event_id,
        video="meet",
    )

@pytest.mark.asyncio
async def test_schedule_fallback():
    req = sample_request()

    provider = ICSCalendarProvider()
    resp = await provider.schedule(req)

    assert resp.status == "created"
    assert resp.event_id == "unit-test-123"

@pytest.mark.asyncio
async def test_e2e_create():
    sample_request1 = sample_request()

    resp = await schedule_meeting(sample_request1, 123)
    assert resp.status == "created"

@pytest.mark.asyncio
async def test_e2e_update():
    sample_request2 = sample_request(event_id="421tb2ojodb3abp0jiooa0g38o", start_time=datetime(2025, 9, 29, 20, 0, tzinfo=pytz.timezone("Europe/Warsaw")), 
    end_time=datetime(2025, 9, 29, 20, 30, tzinfo=pytz.timezone("Europe/Warsaw")))
    resp = await update_meeting(sample_request2)
    assert resp.status == "updated"

@pytest.mark.asyncio
async def test_e2e_update_not_found():
    sample_request2 = sample_request(event_id="421tb2ojodb3abp0jioo", start_time=datetime(2025, 9, 28, 19, 0, tzinfo=pytz.timezone("Europe/Warsaw")), 
    end_time=datetime(2025, 9, 28, 19, 30, tzinfo=pytz.timezone("Europe/Warsaw")))
    resp = await update_meeting(sample_request2)
    assert resp.status == "not found"

@pytest.mark.asyncio
async def test_e2e_cancel():
    sample_request3 = sample_request(event_id="421tb2ojodb3abp0jiooa0g38o")
    resp = await cancel_meeting(sample_request3.event_id)
    assert resp.status == "cancelled"
