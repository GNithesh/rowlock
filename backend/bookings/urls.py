from django.urls import path

from . import views

urlpatterns = [
    path("bookings", views.bookings),
    path("bookings/<str:code>", views.booking_detail),
    path("bookings/<str:code>/release", views.release),
    path("bookings/<str:code>/cancel", views.cancel),
    path("bookings/<str:code>/pay", views.pay),
    path("gateway/<str:ref>", views.simulated_gateway),
    path("payments/webhook", views.webhook),
    path("waitlist", views.waitlist),
    path("waitlist/<int:entry_id>", views.waitlist_entry),
    path("check-in", views.check_in),
]
