from django.contrib import admin

from .models import Booking, Payment, WaitlistEntry


class ReadOnlyAdmin(admin.ModelAdmin):
    """Editing these by hand would skip the locking rules in services.py."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Booking)
class BookingAdmin(ReadOnlyAdmin):
    list_display = ["code", "user", "event", "status", "total", "created_at"]
    list_filter = ["status"]
    search_fields = ["code", "user__email"]


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ["ref", "booking", "amount", "status", "created_at"]
    list_filter = ["status"]


@admin.register(WaitlistEntry)
class WaitlistAdmin(ReadOnlyAdmin):
    list_display = ["user", "section", "status", "created_at"]
    list_filter = ["status"]
