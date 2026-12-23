import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from django.urls import path  # noqa: E402

from events.consumers import SeatConsumer  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_app,
        # Seat status is public, so this socket needs no login.
        "websocket": URLRouter([path("ws/events/<int:event_id>/", SeatConsumer.as_asgi())]),
    }
)
