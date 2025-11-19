from reqs import MeetingRequest, MeetingResponse

class CalendarProvider:

    async def schedule(self, req: MeetingRequest) -> MeetingResponse:
        raise NotImplementedError

    async def update(self, req: MeetingRequest) -> MeetingResponse:
        raise NotImplementedError

    async def cancel(self, event_id: str) -> MeetingResponse:
        raise NotImplementedError