from django.urls import path

from . import views

urlpatterns = [
    path("events", views.event_list),
    path("events/options", views.filter_options),
    path("events/<int:event_id>", views.event_detail),
    path("events/<int:event_id>/seats", views.event_seats),
    path("organiser/events", views.organiser_events),
    path("organiser/events/<int:event_id>", views.organiser_dashboard),
    path("organiser/events/<int:event_id>/staff", views.door_staff),
]
