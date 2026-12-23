import logging

from asgiref.sync import async_to_sync
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.layers import get_channel_layer

logger = logging.getLogger(__name__)


def group_name(event_id):
    return f"event-{event_id}"


class SeatConsumer(AsyncJsonWebsocketConsumer):
    """Pushes seat changes for one event to everyone viewing its seat map."""

    async def connect(self):
        self.group = group_name(self.scope["url_route"]["kwargs"]["event_id"])
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        pass  # Clients only listen.

    async def seats_changed(self, message):
        await self.send_json({"seats": message["seats"]})


def broadcast_seats(event_id, changes):
    """changes is a list of (seat_id, status). Call this after the commit."""
    try:
        async_to_sync(get_channel_layer().group_send)(
            group_name(event_id),
            {
                "type": "seats.changed",
                "seats": [{"id": seat_id, "status": status} for seat_id, status in changes],
            },
        )
    except Exception:
        # The booking is already saved. A lost live update must not turn it
        # into an error; open pages also refetch every 30 seconds.
        logger.exception("Could not broadcast seat changes for event %s", event_id)
